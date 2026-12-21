package ch.irblaster.samsungtv;

import android.app.Activity;
import android.content.Context;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.hardware.ConsumerIrManager;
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

    private ConsumerIrManager ir;
    private TextView status;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        ir = (ConsumerIrManager) getSystemService(Context.CONSUMER_IR_SERVICE);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER_HORIZONTAL);
        root.setBackgroundColor(Color.parseColor("#111418"));
        int p = dp(20);
        root.setPadding(p, dp(40), p, p);

        TextView title = new TextView(this);
        title.setText("Samsung TV");
        title.setTextColor(Color.WHITE);
        title.setTextSize(26);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        root.addView(title);

        status = new TextView(this);
        status.setTextColor(Color.parseColor("#9AA4B2"));
        status.setPadding(0, dp(6), 0, dp(24));
        status.setGravity(Gravity.CENTER);
        status.setText(hasIr() ? "IR-Blaster bereit" : "Kein IR-Blaster gefunden!");
        root.addView(status);

        // Großer Power-Knopf
        Button power = makeButton("⏻", "#D93025", 44);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(dp(160), dp(160));
        lp.bottomMargin = dp(16);
        power.setLayoutParams(lp);
        ((GradientDrawable) power.getBackground()).setCornerRadius(dp(80));
        power.setOnClickListener(v -> send(POWER, "Power"));
        root.addView(power);

        LinearLayout onOff = new LinearLayout(this);
        onOff.addView(sized(makeCmd("EIN", POWER_ON, "#1E8E3E"), dp(120), dp(56)));
        onOff.addView(sized(makeCmd("AUS", POWER_OFF, "#5F6368"), dp(120), dp(56)));
        root.addView(onOff);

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
        root.addView(grid);

        ScrollView sv = new ScrollView(this);
        sv.setFillViewport(true);
        sv.setBackgroundColor(Color.parseColor("#111418"));
        sv.addView(root);
        setContentView(sv);
    }

    private boolean hasIr() {
        return ir != null && ir.hasIrEmitter();
    }

    private Button makeCmd(String label, long code, String color) {
        Button b = makeButton(label, color, 16);
        b.setOnClickListener(v -> send(code, label));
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

    private void send(long code, String name) {
        if (!hasIr()) {
            Toast.makeText(this, "Dieses Handy hat keinen IR-Blaster", Toast.LENGTH_LONG).show();
            return;
        }
        try {
            ir.transmit(FREQ, samsungPattern(code));
            status.setText("Gesendet: " + name);
            buzz();
        } catch (Exception e) {
            status.setText("Fehler: " + e.getMessage());
        }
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
        Vibrator vib = (Vibrator) getSystemService(Context.VIBRATOR_SERVICE);
        if (vib == null) return;
        if (android.os.Build.VERSION.SDK_INT >= 26) {
            vib.vibrate(VibrationEffect.createOneShot(30, VibrationEffect.DEFAULT_AMPLITUDE));
        }
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }
}
