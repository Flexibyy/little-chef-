package ch.irblaster.samsungtv;

import static org.junit.Assert.*;
import org.junit.Test;

public class AudioTest {
    @Test
    public void buildAudioDoesNotOverflow() {
        short[] pcm = MainActivity.buildAudio(MainActivity.samsungPattern(0xE0E040BFL));
        // >300 ms Vorlauf + 2 Frames + Pausen, Stereo bei 48 kHz
        assertTrue(pcm.length > 48000 * 2 * 4 / 10);
        boolean signal = false;
        for (short v : pcm) if (v != 0) { signal = true; break; }
        assertTrue(signal);
    }
}
