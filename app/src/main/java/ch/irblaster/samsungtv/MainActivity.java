package ch.irblaster.samsungtv;

import android.app.Activity;
import android.content.Context;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.hardware.ConsumerIrManager;
import android.media.AudioAttributes;
import android.media.AudioDeviceInfo;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioTrack;
import android.os.Bundle;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.GridLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

/**
 * Minimal-Fernbedienung für Samsung-TVs über den eingebauten IR-Blaster.
 * Samsung-Protokoll (Samsung32): 38 kHz, Header 4500/4500 µs,
 * Bit = 560 µs Puls, Pause 560 µs (0) bzw. 1690 µs (1), MSB zuerst.
 */
public class MainActivity extends Activity {

    private static final int FREQ = 38000;

    // Bekannte Samsung-Codes (32 Bit, wie in LIRC / IRremote)
    private static final long POWER     = 0xE0E040BFL; // Ein/Aus umschalten
    private static final long POWER_ON  = 0xE0E09966L; // Diskret EIN (viele Modelle)
    private static final long POWER_OFF = 0xE0E019E6L; // Diskret AUS
    private static final long VOL_UP    = 0xE0E0E01FL;
    private static final long VOL_DOWN  = 0xE0E0D02FL;
    private static final long MUTE      = 0xE0E0F00FL;
    private static final long CH_UP     = 0xE0E048B7L;
    private static final long CH_DOWN   = 0xE0E008F7L;
    private static final long SOURCE    = 0xE0E0807FL;
    private static final long HOME      = 0xE0E09E61L;
    private static final long UP        = 0xE0E006F9L;
    private static final long DOWN      = 0xE0E08679L;
    private static final long LEFT      = 0xE0E0A659L;
    private static final long RIGHT     = 0xE0E046B9L;
    private static final long OK        = 0xE0E016E9L;
    private static final long BACK      = 0xE0E01AE5L;

    private static final int SAMPLE_RATE = 48000;
    private static final int AUDIO_CARRIER = 19000; // 2 x 19 kHz gegenphasig = 38 kHz an der IR-LED

    private ConsumerIrManager ir;
    private AudioManager audio;
    private TextView status;
    private Button modeBtn;
    private static final int MODE_IR = 0, MODE_TIQIAA = 1, MODE_AUDIO = 2;
    private static final String ACTION_USB_PERMISSION = "ch.irblaster.samsungtv.USB_PERMISSION";
    private int mode;
    private android.hardware.usb.UsbManager usb;
    private TiqiaaUsb tiqiaa;
    private int[] pendingPattern;
    private String pendingName;
    private int pendingLearnSlot = -1;
    private LinearLayout tvPage, lightPage;
    private Button tabTv, tabLight;
    private final Button[] learnButtons = new Button[LightCodes.SLOTS.length];
    private final java.util.concurrent.ExecutorService worker =
            java.util.concurrent.Executors.newSingleThreadExecutor();

    private final android.content.BroadcastReceiver usbReceiver = new android.content.BroadcastReceiver() {
        @Override
        public void onReceive(Context c, android.content.Intent intent) {
            String a = intent.getAction();
            if (ACTION_USB_PERMISSION.equals(a)) {
                boolean ok = intent.getBooleanExtra(android.hardware.usb.UsbManager.EXTRA_PERMISSION_GRANTED, false);
                if (ok && pendingLearnSlot >= 0) {
                    int slot = pendingLearnSlot;
                    pendingLearnSlot = -1;
                    learn(slot);
                } else if (ok && pendingPattern != null) {
                    int[] p = pendingPattern;
                    pendingPattern = null;
                    sendTiqiaa(p, pendingName);
                } else if (!ok) {
                    status.setText("USB-Zugriff verweigert");
                }
            } else if (android.hardware.usb.UsbManager.ACTION_USB_DEVICE_DETACHED.equals(a)) {
                closeTiqiaa();
                updateMode();
            }
        }
    };
    private volatile boolean sending;

    @android.annotation.SuppressLint("UnspecifiedRegisterReceiverFlag") // nur < Android 13
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        final android.content.SharedPreferences prefs = getSharedPreferences("crash", MODE_PRIVATE);
        final Thread.UncaughtExceptionHandler def = Thread.getDefaultUncaughtExceptionHandler();
        Thread.setDefaultUncaughtExceptionHandler((t, e) -> {
            java.io.StringWriter sw = new java.io.StringWriter();
            e.printStackTrace(new java.io.PrintWriter(sw));
            prefs.edit().putString("last", sw.toString()).commit();
            if (def != null) def.uncaughtException(t, e);
        });
        String last = prefs.getString("last", null);
        if (last != null) {
            prefs.edit().remove("last").apply();
            new android.app.AlertDialog.Builder(this)
                    .setTitle("Letzter Absturz (bitte Screenshot schicken)")
                    .setMessage(last.length() > 1500 ? last.substring(0, 1500) : last)
                    .setPositiveButton("OK", null).show();
        }
        ir = (ConsumerIrManager) getSystemService(Context.CONSUMER_IR_SERVICE);
        audio = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
        usb = (android.hardware.usb.UsbManager) getSystemService(Context.USB_SERVICE);
        mode = defaultMode();
        android.content.IntentFilter filter = new android.content.IntentFilter(ACTION_USB_PERMISSION);
        filter.addAction(android.hardware.usb.UsbManager.ACTION_USB_DEVICE_DETACHED);
        if (android.os.Build.VERSION.SDK_INT >= 33) {
            registerReceiver(usbReceiver, filter, Context.RECEIVER_NOT_EXPORTED);
        } else {
            registerReceiver(usbReceiver, filter);
        }

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER_HORIZONTAL);
        root.setBackgroundColor(Color.parseColor("#111418"));
        int p = dp(20);
        root.setPadding(p, dp(40), p, p);

        LinearLayout tabs = new LinearLayout(this);
        tabTv = makeButton("📺 TV", "#1A73E8", 16);
        tabLight = makeButton("🎄 Lichterkette", "#2A2F36", 16);
        tabs.addView(sized(tabTv, dp(150), dp(48)));
        tabs.addView(sized(tabLight, dp(150), dp(48)));
        tabTv.setOnClickListener(v -> showPage(false));
        tabLight.setOnClickListener(v -> showPage(true));
        root.addView(tabs);

        status = new TextView(this);
        status.setTextColor(Color.parseColor("#9AA4B2"));
        status.setPadding(0, dp(6), 0, dp(24));
        status.setGravity(Gravity.CENTER);
        root.addView(status);

        modeBtn = makeButton("", "#1A73E8", 15);
        LinearLayout.LayoutParams mlp = new LinearLayout.LayoutParams(dp(260), dp(48));
        mlp.bottomMargin = dp(20);
        modeBtn.setLayoutParams(mlp);
        modeBtn.setOnClickListener(v -> { mode = (mode + 1) % 3; updateMode(); });
        root.addView(modeBtn);
        updateMode();

        Button usbInfo = makeButton("USB-Info anzeigen", "#5F6368", 14);
        LinearLayout.LayoutParams ulp = new LinearLayout.LayoutParams(dp(260), dp(44));
        ulp.bottomMargin = dp(20);
        usbInfo.setLayoutParams(ulp);
        usbInfo.setOnClickListener(v -> showUsbInfo());
        root.addView(usbInfo);

        tvPage = new LinearLayout(this);
        tvPage.setOrientation(LinearLayout.VERTICAL);
        tvPage.setGravity(Gravity.CENTER_HORIZONTAL);
        root.addView(tvPage);
        lightPage = buildLightPage();
        root.addView(lightPage);
        lightPage.setVisibility(View.GONE);

        // Großer Power-Knopf
        Button power = makeButton("POWER", "#D93025", 30);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(dp(160), dp(160));
        lp.bottomMargin = dp(16);
        power.setLayoutParams(lp);
        ((GradientDrawable) power.getBackground()).setCornerRadius(dp(80));
        power.setOnClickListener(v -> sendPattern(samsungPattern(POWER), 2, "Power"));
        tvPage.addView(power);

        LinearLayout onOff = new LinearLayout(this);
        onOff.addView(sized(makeCmd("EIN", POWER_ON, "#1E8E3E"), dp(120), dp(56)));
        onOff.addView(sized(makeCmd("AUS", POWER_OFF, "#5F6368"), dp(120), dp(56)));
        tvPage.addView(onOff);

        GridLayout grid = new GridLayout(this);
        grid.setColumnCount(3);
        grid.setPadding(0, dp(24), 0, 0);
        Object[][] keys = {
                {"VOL +", VOL_UP}, {"▲", UP}, {"CH +", CH_UP},
                {"◀", LEFT}, {"OK", OK}, {"▶", RIGHT},
                {"VOL −", VOL_DOWN}, {"▼", DOWN}, {"CH −", CH_DOWN},
                {"Mute", MUTE}, {"Home", HOME}, {"Zurück", BACK},
                {"Quelle", SOURCE},
        };
        for (Object[] k : keys) {
            grid.addView(sized(makeCmd((String) k[0], (Long) k[1], "#2A2F36"), dp(96), dp(56)));
        }
        tvPage.addView(grid);

        ScrollView sv = new ScrollView(this);
        sv.setFillViewport(true);
        sv.setBackgroundColor(Color.parseColor("#111418"));
        sv.addView(root);
        setContentView(sv);
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (modeBtn != null) updateMode();
    }

    @Override
    protected void onNewIntent(android.content.Intent intent) {
        super.onNewIntent(intent);
        // Stick wurde eingesteckt -> automatisch auf Tiqiaa umschalten
        if (tiqiaaDevice() != null) { mode = MODE_TIQIAA; updateMode(); }
    }

    @Override
    protected void onDestroy() {
        try { unregisterReceiver(usbReceiver); } catch (Exception ignored) { }
        worker.execute(this::closeTiqiaa);
        worker.shutdown();
        super.onDestroy();
    }

    private int defaultMode() {
        if (tiqiaaDevice() != null) return MODE_TIQIAA;
        if (hasIr()) return MODE_IR;
        return MODE_AUDIO;
    }

    private android.hardware.usb.UsbDevice tiqiaaDevice() {
        try { return usb == null ? null : TiqiaaUsb.find(usb); } catch (Throwable t) { return null; }
    }

    private void updateMode() {
        if (mode == MODE_TIQIAA) {
            modeBtn.setText("Modus: USB-Stick (Tiqiaa)");
            status.setText(tiqiaaDevice() != null
                    ? "Tiqiaa-Stick erkannt – bereit"
                    : "Tiqiaa-Stick einstecken (nicht erkannt)");
            return;
        }
        modeBtn.setText(mode == MODE_AUDIO ? "Modus: Audio-Blaster" : "Modus: Eingebauter IR");
        if (mode == MODE_AUDIO) {
            status.setText(usbAudioConnected()
                    ? "USB-C-Blaster erkannt – bereit"
                    : "USB-C-Blaster einstecken (nicht erkannt)");
        } else {
            status.setText(hasIr() ? "Eingebauter IR-Blaster bereit" : "Kein eingebauter IR-Blaster!");
        }
    }

    /** Listet alle angeschlossenen USB-Geräte mit IDs, Interfaces und Endpoints. */
    private void showUsbInfo() {
        StringBuilder sb = new StringBuilder();
        try {
            android.hardware.usb.UsbManager um =
                    (android.hardware.usb.UsbManager) getSystemService(Context.USB_SERVICE);
            java.util.Map<String, android.hardware.usb.UsbDevice> list = um.getDeviceList();
            if (list.isEmpty()) sb.append("Kein USB-Gerät gefunden.\n(OTG in den Einstellungen aktiviert?)");
            for (android.hardware.usb.UsbDevice d : list.values()) {
                sb.append(String.format("VID %04X  PID %04X\n", d.getVendorId(), d.getProductId()));
                sb.append("Klasse ").append(d.getDeviceClass()).append("/").append(d.getDeviceSubclass()).append("\n");
                if (android.os.Build.VERSION.SDK_INT >= 21) {
                    try { sb.append("Hersteller: ").append(d.getManufacturerName()).append("\n"); } catch (Throwable ignored) { }
                    try { sb.append("Produkt: ").append(d.getProductName()).append("\n"); } catch (Throwable ignored) { }
                }
                for (int i = 0; i < d.getInterfaceCount(); i++) {
                    android.hardware.usb.UsbInterface itf = d.getInterface(i);
                    sb.append(" IF").append(i).append(": Klasse ").append(itf.getInterfaceClass())
                      .append("/").append(itf.getInterfaceSubclass()).append("/").append(itf.getInterfaceProtocol()).append("\n");
                    for (int e = 0; e < itf.getEndpointCount(); e++) {
                        android.hardware.usb.UsbEndpoint ep = itf.getEndpoint(e);
                        sb.append(String.format("   EP 0x%02X typ %d max %d\n",
                                ep.getAddress(), ep.getType(), ep.getMaxPacketSize()));
                    }
                }
                sb.append("\n");
            }
            if (audio != null && android.os.Build.VERSION.SDK_INT >= 23) {
                sb.append("Audio-Ausgänge:\n");
                for (AudioDeviceInfo ad : audio.getDevices(AudioManager.GET_DEVICES_OUTPUTS)) {
                    sb.append(" ").append(ad.getProductName()).append(" (Typ ").append(ad.getType()).append(")\n");
                }
            }
        } catch (Throwable t) {
            sb.append("Fehler: ").append(t);
        }
        TextView tv = new TextView(this);
        tv.setText(sb.toString());
        tv.setTextIsSelectable(true);
        tv.setTypeface(Typeface.MONOSPACE);
        tv.setPadding(dp(20), dp(12), dp(20), dp(12));
        ScrollView sc = new ScrollView(this);
        sc.addView(tv);
        new android.app.AlertDialog.Builder(this)
                .setTitle("USB-Geräte")
                .setView(sc)
                .setPositiveButton("OK", null).show();
    }

    private boolean usbAudioConnected() {
        if (android.os.Build.VERSION.SDK_INT < 23 || audio == null) return true;
        for (AudioDeviceInfo d : audio.getDevices(AudioManager.GET_DEVICES_OUTPUTS)) {
            int t = d.getType();
            if (t == AudioDeviceInfo.TYPE_USB_HEADSET || t == AudioDeviceInfo.TYPE_USB_DEVICE
                    || t == AudioDeviceInfo.TYPE_WIRED_HEADSET || t == AudioDeviceInfo.TYPE_WIRED_HEADPHONES) {
                return true;
            }
        }
        return false;
    }

    private boolean hasIr() {
        return ir != null && ir.hasIrEmitter();
    }

    private Button makeCmd(String label, long code, String color) {
        Button b = makeButton(label, color, 16);
        b.setOnClickListener(v -> sendPattern(samsungPattern(code), 2, label));
        return b;
    }

    private Button makeButton(String label, String color, int textSize) {
        Button b = new Button(this);
        b.setText(label);
        b.setAllCaps(false);
        b.setTextColor(Color.WHITE);
        b.setTextSize(textSize);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(Color.parseColor(color));
        bg.setCornerRadius(dp(14));
        b.setBackground(bg);
        return b;
    }

    private View sized(View v, int w, int h) {
        android.view.ViewGroup.MarginLayoutParams mlp = new android.view.ViewGroup.MarginLayoutParams(w, h);
        int m = dp(5);
        mlp.setMargins(m, m, m, m);
        v.setLayoutParams(mlp);
        return v;
    }

    /** Sendet ein µs-Muster (beginnt mit Puls) über den gewählten Sender. */
    private void sendPattern(int[] pattern, int repeats, String name) {
        int[] full = repeatPattern(pattern, repeats, 46000);
        if (mode == MODE_TIQIAA) {
            sendTiqiaa(full, name);
            return;
        }
        if (mode == MODE_AUDIO) {
            sendAudio(full, name);
            return;
        }
        if (!hasIr()) {
            Toast.makeText(this, "Dieses Handy hat keinen IR-Blaster", Toast.LENGTH_LONG).show();
            return;
        }
        try {
            ir.transmit(FREQ, full);
            status.setText("Gesendet: " + name);
            buzz();
        } catch (Throwable e) {
            status.setText("Fehler: " + e);
        }
    }

    /** Muster n-mal hintereinander mit Pause dazwischen. */
    static int[] repeatPattern(int[] p, int repeats, int gapUs) {
        if (repeats <= 1) return p;
        int[] out = new int[p.length * repeats + (repeats - 1)];
        int i = 0;
        for (int r = 0; r < repeats; r++) {
            if (r > 0) out[i++] = gapUs;
            System.arraycopy(p, 0, out, i, p.length);
            i += p.length;
        }
        return out;
    }

    /** Fragt bei Bedarf die USB-Berechtigung an. @return true wenn Zugriff schon da ist */
    private boolean ensureUsbPermission(android.hardware.usb.UsbDevice dev) {
        if (usb.hasPermission(dev)) return true;
        android.content.Intent i = new android.content.Intent(ACTION_USB_PERMISSION).setPackage(getPackageName());
        int flags = android.os.Build.VERSION.SDK_INT >= 31 ? android.app.PendingIntent.FLAG_MUTABLE : 0;
        usb.requestPermission(dev, android.app.PendingIntent.getBroadcast(this, 0, i, flags));
        status.setText("USB-Zugriff erlauben …");
        return false;
    }

    private void sendTiqiaa(int[] pattern, String name) {
        android.hardware.usb.UsbDevice dev = tiqiaaDevice();
        if (dev == null) {
            status.setText("Tiqiaa-Stick nicht gefunden – einstecken");
            return;
        }
        if (!ensureUsbPermission(dev)) {
            pendingPattern = pattern;
            pendingName = name;
            return;
        }
        status.setText("Sende " + name + " …");
        worker.execute(() -> {
            String result;
            try {
                if (tiqiaa == null) tiqiaa = new TiqiaaUsb(usb, dev);
                tiqiaa.sendIr(pattern, 1, 50000);
                result = "Gesendet: " + name + " (Tiqiaa)";
            } catch (Throwable e) {
                closeTiqiaa();
                result = "Fehler: " + e.getMessage();
            }
            final String r = result;
            runOnUiThread(() -> { status.setText(r); buzz(); });
        });
    }

    private void closeTiqiaa() {
        if (tiqiaa != null) {
            try { tiqiaa.close(); } catch (Throwable ignored) { }
            tiqiaa = null;
        }
    }

    /**
     * USB-C-/Klinken-Blaster: Die IR-LEDs hängen zwischen linkem und rechtem Kanal.
     * Links +19 kHz, rechts gegenphasig -> die LEDs blinken mit 38 kHz.
     */
    private void sendAudio(int[] pattern, String name) {
        if (sending) return;
        sending = true;
        status.setText("Sende " + name + " …");
        new Thread(() -> {
            String result;
            int oldVol = audio.getStreamVolume(AudioManager.STREAM_MUSIC);
            AudioTrack track = null;
            try {
                short[] pcm = buildAudio(pattern);
                setVolume(audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC));
                track = new AudioTrack(
                        new AudioAttributes.Builder()
                                .setUsage(AudioAttributes.USAGE_MEDIA)
                                .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build(),
                        new AudioFormat.Builder()
                                .setSampleRate(SAMPLE_RATE)
                                .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                                .setChannelMask(AudioFormat.CHANNEL_OUT_STEREO).build(),
                        pcm.length * 2, AudioTrack.MODE_STATIC, AudioManager.AUDIO_SESSION_ID_GENERATE);
                track.write(pcm, 0, pcm.length);
                track.play();
                Thread.sleep((pcm.length / 2) * 1000L / SAMPLE_RATE + 100);
                result = "Gesendet: " + name + " (Audio)";
            } catch (Throwable e) {
                result = "Fehler: " + e;
            } finally {
                if (track != null) { try { track.stop(); } catch (Exception ignored) {} track.release(); }
                setVolume(oldVol);
                sending = false;
            }
            final String r = result;
            runOnUiThread(() -> { status.setText(r); buzz(); });
        }).start();
    }

    private void setVolume(int v) {
        try { audio.setStreamVolume(AudioManager.STREAM_MUSIC, v, 0); } catch (Throwable ignored) { }
    }

    /** Pattern (µs) -> Stereo-PCM. 300 ms Stille vorab, damit der USB-DAC aufwacht. */
    static short[] buildAudio(int[] pattern) {
        java.util.ArrayList<int[]> segs = new java.util.ArrayList<>();
        segs.add(new int[]{0, 300000});
        for (int i = 0; i < pattern.length; i++) segs.add(new int[]{i % 2 == 0 ? 1 : 0, pattern[i]});
        segs.add(new int[]{0, 50000});
        int total = 0;
        for (int[] sg : segs) total += (int) Math.round(sg[1] * (double) SAMPLE_RATE / 1e6);
        short[] out = new short[total * 2];
        int n = 0;
        for (int[] sg : segs) {
            int len = (int) Math.round(sg[1] * (double) SAMPLE_RATE / 1e6);
            for (int k = 0; k < len; k++, n++) {
                short v = 0;
                if (sg[0] == 1) {
                    v = (short) (Math.sin(2 * Math.PI * AUDIO_CARRIER * n / SAMPLE_RATE) * 32767);
                }
                out[2 * n] = v;
                out[2 * n + 1] = (short) -v;
            }
        }
        return out;
    }

    /** NEC-Muster (Lichterketten, LED-Strips): Header 9000/4500 µs, 32 Bit MSB zuerst wie in IRremote notiert. */
    static int[] necPattern(long code) {
        int[] p = new int[2 + 32 * 2 + 1];
        int i = 0;
        p[i++] = 9000;
        p[i++] = 4500;
        for (int bit = 31; bit >= 0; bit--) {
            p[i++] = 560;
            p[i++] = ((code >> bit) & 1) == 1 ? 1690 : 560;
        }
        p[i] = 560;
        return p;
    }

    private void showPage(boolean light) {
        tvPage.setVisibility(light ? View.GONE : View.VISIBLE);
        lightPage.setVisibility(light ? View.VISIBLE : View.GONE);
        ((GradientDrawable) tabTv.getBackground()).setColor(Color.parseColor(light ? "#2A2F36" : "#1A73E8"));
        ((GradientDrawable) tabLight.getBackground()).setColor(Color.parseColor(light ? "#1E8E3E" : "#2A2F36"));
    }

    private TextView heading(String t) {
        TextView h = new TextView(this);
        h.setText(t);
        h.setTextColor(Color.WHITE);
        h.setTextSize(17);
        h.setTypeface(Typeface.DEFAULT_BOLD);
        h.setPadding(0, dp(22), 0, dp(4));
        return h;
    }

    private TextView hint(String t) {
        TextView h = new TextView(this);
        h.setText(t);
        h.setTextColor(Color.parseColor("#9AA4B2"));
        h.setTextSize(13);
        h.setGravity(Gravity.CENTER);
        h.setPadding(0, 0, 0, dp(6));
        return h;
    }

    private LinearLayout buildLightPage() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setGravity(Gravity.CENTER_HORIZONTAL);

        page.addView(heading("Deine Fernbedienung (anlernen)"));
        page.addView(hint("Lange drücken = Taste anlernen (Tiqiaa-Stick)\nKurz drücken = senden"));
        GridLayout g = new GridLayout(this);
        g.setColumnCount(3);
        for (int i = 0; i < LightCodes.SLOTS.length; i++) {
            final int slot = i;
            Button b = makeButton(LightCodes.SLOTS[i], "#2A2F36", 15);
            b.setOnClickListener(v -> sendLearned(slot));
            b.setOnLongClickListener(v -> { learn(slot); return true; });
            learnButtons[i] = b;
            g.addView(sized(b, dp(96), dp(52)));
        }
        page.addView(g);
        refreshLearned();

        page.addView(heading("Standard 24-Tasten-RGB"));
        page.addView(hint("Die häufigste Lichterketten-/LED-Fernbedienung"));
        page.addView(codeGrid(LightCodes.KEYS_24, 4));

        page.addView(heading("Standard 44-Tasten-RGB"));
        page.addView(codeGrid(LightCodes.KEYS_44, 4));
        return page;
    }

    private GridLayout codeGrid(Object[][] keys, int cols) {
        GridLayout g = new GridLayout(this);
        g.setColumnCount(cols);
        for (Object[] k : keys) {
            String label = (String) k[0];
            long code = (Long) k[1];
            String color = (String) k[2];
            Button b = makeButton(label, color, 13);
            if (isLight(color)) b.setTextColor(Color.BLACK);
            b.setOnClickListener(v -> sendPattern(necPattern(code), 1, label));
            g.addView(sized(b, dp(72), dp(48)));
        }
        return g;
    }

    private static boolean isLight(String hex) {
        int c = Color.parseColor(hex);
        return (Color.red(c) * 299 + Color.green(c) * 587 + Color.blue(c) * 114) / 1000 > 160;
    }

    private android.content.SharedPreferences learnedPrefs() {
        return getSharedPreferences("learned", MODE_PRIVATE);
    }

    private int[] loadLearned(int slot) {
        String v = learnedPrefs().getString("slot" + slot, null);
        if (v == null || v.isEmpty()) return null;
        String[] parts = v.split(",");
        int[] p = new int[parts.length];
        for (int i = 0; i < p.length; i++) p[i] = Integer.parseInt(parts[i]);
        return p;
    }

    private void refreshLearned() {
        for (int i = 0; i < learnButtons.length; i++) {
            boolean has = loadLearned(i) != null;
            ((GradientDrawable) learnButtons[i].getBackground())
                    .setColor(Color.parseColor(has ? "#1E8E3E" : "#2A2F36"));
        }
    }

    private void sendLearned(int slot) {
        int[] p = loadLearned(slot);
        if (p == null) {
            status.setText("„" + LightCodes.SLOTS[slot] + "“ noch nicht angelernt – lange drücken");
            return;
        }
        sendPattern(p, 1, LightCodes.SLOTS[slot]);
    }

    private void learn(int slot) {
        android.hardware.usb.UsbDevice dev = tiqiaaDevice();
        if (dev == null) {
            status.setText("Anlernen geht nur mit dem Tiqiaa-Stick – einstecken");
            return;
        }
        if (!ensureUsbPermission(dev)) {
            pendingLearnSlot = slot;
            return;
        }
        final String name = LightCodes.SLOTS[slot];
        final android.app.AlertDialog dlg = new android.app.AlertDialog.Builder(this)
                .setTitle("„" + name + "“ anlernen")
                .setMessage("Original-Fernbedienung auf den Stick richten (5–10 cm) und die Taste kurz drücken …")
                .setCancelable(false)
                .show();
        worker.execute(() -> {
            String result;
            try {
                if (tiqiaa == null) tiqiaa = new TiqiaaUsb(usb, dev);
                int[] p = tiqiaa.learn(10000);
                if (p == null) {
                    result = "Kein Signal empfangen – nochmal versuchen";
                } else {
                    StringBuilder sb = new StringBuilder();
                    for (int i = 0; i < p.length; i++) { if (i > 0) sb.append(','); sb.append(p[i]); }
                    learnedPrefs().edit().putString("slot" + slot, sb.toString()).apply();
                    result = "„" + name + "“ angelernt (" + (p.length + 1) / 2 + " Impulse)";
                }
            } catch (Throwable e) {
                closeTiqiaa();
                result = "Fehler beim Anlernen: " + e.getMessage();
            }
            final String r = result;
            runOnUiThread(() -> {
                try { dlg.dismiss(); } catch (Exception ignored) { }
                status.setText(r);
                refreshLearned();
                buzz();
            });
        });
    }

    /** Baut das Puls/Pausen-Muster (Mikrosekunden) für einen Samsung32-Code. */
    static int[] samsungPattern(long code) {
        int[] p = new int[2 + 32 * 2 + 1];
        int i = 0;
        p[i++] = 4500;
        p[i++] = 4500;
        for (int bit = 31; bit >= 0; bit--) {
            p[i++] = 560;
            p[i++] = ((code >> bit) & 1) == 1 ? 1690 : 560;
        }
        p[i] = 560; // Stopp-Bit
        return p;
    }

    private void buzz() {
        try {
            Vibrator vib = (Vibrator) getSystemService(Context.VIBRATOR_SERVICE);
            if (vib == null) return;
            if (android.os.Build.VERSION.SDK_INT >= 26) {
                vib.vibrate(VibrationEffect.createOneShot(30, VibrationEffect.DEFAULT_AMPLITUDE));
            } else {
                vib.vibrate(30);
            }
        } catch (Throwable ignored) { }
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }
}
