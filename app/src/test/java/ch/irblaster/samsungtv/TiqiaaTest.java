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
}
