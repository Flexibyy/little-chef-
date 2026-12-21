package ch.irblaster.samsungtv;

import static org.junit.Assert.*;
import org.junit.Test;

public class TiqiaaTest {
    @Test
    public void encodesSamsungFrameWithCorrectTiming() {
        int[] p = MainActivity.samsungPattern(0xE0E040BFL);
        byte[] b = TiqiaaUsb.encode(p, 1, 46000);
        long markUs = 0, totalUs = 0;
        for (byte x : b) {
            int v = x & 0xFF;
            int us = (v & 0x7F) * 16;
            totalUs += us;
            if ((v & 0x80) != 0) markUs += us;
        }
        long expMark = 4500 + 33 * 560, expTotal = 46000;
        for (int x : p) expTotal += x;
        assertTrue(Math.abs(markUs - expMark) < 40);
        assertTrue(Math.abs(totalUs - expTotal) < 20);
        // Header: 4500 µs an = 281 Ticks -> 127,127,27 mit Bit7
        assertEquals((byte) (0x80 | 127), b[0]);
        assertEquals((byte) (0x80 | 127), b[1]);
    }

    @Test
    public void learnRoundTrip() {
        // Ein NEC-Signal wie vom Stick empfangen (gleiches Byteformat) muss sich zurückwandeln lassen
        int[] p = MainActivity.necPattern(0x00F7C03FL);
        byte[] raw = TiqiaaUsb.encode(p, 1, 40000);
        int[] back = TiqiaaUsb.decode(raw);
        assertNotNull(back);
        assertEquals(p.length, back.length);
        for (int i = 0; i < p.length; i++) assertTrue("i=" + i, Math.abs(p[i] - back[i]) <= 32);
    }

    @Test
    public void learnRemovesCarrierAndInversion() {
        // Invertiert (Ruhepegel = an) und mit Trägerlücken im Puls
        java.io.ByteArrayOutputStream b = new java.io.ByteArrayOutputStream();
        for (int i = 0; i < 13; i++) b.write(0x80 | 127);         // 26 ms Ruhe (invertiert: an)
        for (int k = 0; k < 6; k++) {
            for (int c = 0; c < 20; c++) { b.write(1); b.write(0x80 | 1); } // Puls mit Träger: 640 µs
            b.write(0x80 | 35);                                    // Pause 560 µs
        }
        int[] back = TiqiaaUsb.decode(b.toByteArray());
        assertNotNull(back);
        assertTrue(back.length >= 5);
        assertTrue(back[0] > 500 && back[0] < 800);
        assertTrue(back[1] > 400 && back[1] < 700);
    }
}
