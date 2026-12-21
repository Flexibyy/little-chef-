package ch.irblaster.samsungtv;

import android.hardware.usb.UsbConstants;
import android.hardware.usb.UsbDevice;
import android.hardware.usb.UsbDeviceConnection;
import android.hardware.usb.UsbEndpoint;
import android.hardware.usb.UsbInterface;
import android.hardware.usb.UsbManager;

import java.io.ByteArrayOutputStream;
import java.io.IOException;

/**
 * Treiber für den Tiqiaa "Tview" USB-IR-Stick (VID 0x10C4, PID 0x8468, ZaZa Remote).
 * Protokoll nach dem Reverse Engineering von XenRE/tiqiaa-usb-ir:
 *  - Reports: [0x02, FragSize(=Nutzdaten+3), PacketIdx 1..15, FragCount, FragIdx, Nutzdaten ≤56], auf 61 Byte aufgefüllt
 *  - Paket:   "ST" CmdId(1..127) CmdTyp ... "EN"
 *  - Senden:  'S' (Sendemodus), dann 'D' + FreqIndex(0 = 38 kHz) + IR-Daten
 *  - IR-Daten: je Byte Bit7 = LED an, Bit0-6 = Dauer in 16-µs-Ticks
 */
public class TiqiaaUsb {

    public static final int VID = 0x10C4;
    public static final int PID = 0x8468;

    private static final int TICK_US = 16;
    private static final int MAX_FRAG = 56;
    private static final int REPORT_LEN = 61;

    private final UsbDeviceConnection conn;
    private final UsbInterface intf;
    private final UsbEndpoint epOut;
    private final UsbEndpoint epIn;
    private int cmdId = 0;
    private int packetIdx = 0;
    private boolean sendMode = false;

    public static boolean isTiqiaa(UsbDevice d) {
        return d.getVendorId() == VID && d.getProductId() == PID;
    }

    public static UsbDevice find(UsbManager um) {
        for (UsbDevice d : um.getDeviceList().values()) if (isTiqiaa(d)) return d;
        return null;
    }

    public TiqiaaUsb(UsbManager um, UsbDevice dev) throws IOException {
        intf = dev.getInterface(0);
        UsbEndpoint in = null, out = null;
        for (int i = 0; i < intf.getEndpointCount(); i++) {
            UsbEndpoint ep = intf.getEndpoint(i);
            if (ep.getDirection() == UsbConstants.USB_DIR_IN) in = ep; else out = ep;
        }
        if (in == null || out == null) throw new IOException("Endpoints nicht gefunden");
        epIn = in;
        epOut = out;
        conn = um.openDevice(dev);
        if (conn == null) throw new IOException("USB-Gerät lässt sich nicht öffnen");
        if (!conn.claimInterface(intf, true)) {
            conn.close();
            throw new IOException("USB-Interface belegt");
        }
        drain();
    }

    public void close() {
        try { sendPacket(cmd('L')); } catch (Exception ignored) { }
        try { conn.releaseInterface(intf); } catch (Exception ignored) { }
        conn.close();
    }

    /** Sendet ein Puls/Pausen-Muster in µs (erstes Element = Puls). */
    public synchronized void sendIr(int[] patternUs, int repeats, int gapUs) throws IOException {
        if (!sendMode) {
            sendPacket(cmd('S'));
            readReplies(300);
            sendMode = true;
        }
        byte[] ir = encode(patternUs, repeats, gapUs);
        ByteArrayOutputStream p = new ByteArrayOutputStream();
        p.write('S'); p.write('T');
        p.write(nextCmdId());
        p.write('D');
        p.write(0); // Frequenz-Index 0 = 38 kHz
        p.write(ir, 0, ir.length);
        p.write('E'); p.write('N');
        sendPacket(p.toByteArray());
        readReplies(400);
    }

    /** µs-Muster -> Tiqiaa-Bytes mit Fehlerausgleich über die gesamte Dauer. */
    static byte[] encode(int[] patternUs, int repeats, int gapUs) {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        long timeUs = 0, sentTicks = 0;
        for (int r = 0; r < repeats; r++) {
            for (int i = 0; i < patternUs.length; i++) {
                timeUs += patternUs[i];
                int ticks = (int) (timeUs / TICK_US - sentTicks);
                sentTicks += ticks;
                boolean mark = (i % 2) == 0;
                while (ticks > 0) {
                    int b = Math.min(ticks, 127);
                    ticks -= b;
                    out.write(mark ? (b | 0x80) : b);
                }
            }
            // Pause nach dem Frame (Muster endet mit Puls)
            timeUs += gapUs;
            int ticks = (int) (timeUs / TICK_US - sentTicks);
            sentTicks += ticks;
            while (ticks > 0) {
                int b = Math.min(ticks, 127);
                ticks -= b;
                out.write(b);
            }
        }
        return out.toByteArray();
    }

    private byte[] cmd(char type) {
        return new byte[]{'S', 'T', (byte) nextCmdId(), (byte) type, 'E', 'N'};
    }

    private int nextCmdId() {
        cmdId = (cmdId % 0x7F) + 1;
        return cmdId;
    }

    private void sendPacket(byte[] data) throws IOException {
        packetIdx = (packetIdx % 15) + 1;
        int fragCount = (data.length + MAX_FRAG - 1) / MAX_FRAG;
        for (int f = 0; f < fragCount; f++) {
            int off = f * MAX_FRAG;
            int len = Math.min(MAX_FRAG, data.length - off);
            byte[] rep = new byte[REPORT_LEN];
            rep[0] = 0x02;
            rep[1] = (byte) (len + 3);
            rep[2] = (byte) packetIdx;
            rep[3] = (byte) fragCount;
            rep[4] = (byte) (f + 1);
            System.arraycopy(data, off, rep, 5, len);
            int n = -1;
            for (int attempt = 0; attempt < 5 && n < 0; attempt++) {
                n = conn.bulkTransfer(epOut, rep, rep.length, 2000);
                if (n < 0) sleep(100);
            }
            if (n < 0) throw new IOException("USB-Schreiben fehlgeschlagen");
        }
    }

    /** Liest Antworten des Sticks (nur zum Leeren/Synchronisieren). */
    private void readReplies(int totalMs) {
        byte[] buf = new byte[64];
        long end = System.currentTimeMillis() + totalMs;
        while (System.currentTimeMillis() < end) {
            int n = conn.bulkTransfer(epIn, buf, buf.length, 100);
            if (n > 0) {
                // Antwort auf Daten-Befehl: Typ 'O' = Ausgabe fertig
                for (int i = 0; i + 3 < n; i++) {
                    if (buf[i] == 'S' && buf[i + 1] == 'T' && buf[i + 3] == 'O') return;
                }
            }
        }
    }

    private void drain() {
        byte[] buf = new byte[64];
        for (int i = 0; i < 10; i++) {
            if (conn.bulkTransfer(epIn, buf, buf.length, 50) <= 0) break;
        }
    }

    private static void sleep(long ms) {
        try { Thread.sleep(ms); } catch (InterruptedException ignored) { }
    }
}
