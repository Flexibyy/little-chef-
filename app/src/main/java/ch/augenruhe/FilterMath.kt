package ch.augenruhe

import android.graphics.Color
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZonedDateTime
import kotlin.math.acos
import kotlin.math.asin
import kotlin.math.cos
import kotlin.math.ln
import kotlin.math.pow
import kotlin.math.roundToInt
import kotlin.math.sin

object FilterMath {

    /** Farbtemperatur → RGB (0..1), Näherung nach Tanner Helland. Unter ~600 K reines Rot. */
    fun kelvinToRgb(kelvin: Int): FloatArray {
        val t = kelvin / 100.0
        val r = if (t <= 66) 255.0 else 329.698727446 * (t - 60).pow(-0.1332047592)
        val g = if (t <= 66) 99.4708025861 * ln(t) - 161.1195681661
        else 288.1221695283 * (t - 60).pow(-0.0755148492)
        val b = when {
            t >= 66 -> 255.0
            t <= 19 -> 0.0
            else -> 138.5177312231 * ln(t - 10) - 305.0447927307
        }
        return floatArrayOf(
            (r.coerceIn(0.0, 255.0) / 255).toFloat(),
            (g.coerceIn(0.0, 255.0) / 255).toFloat(),
            (b.coerceIn(0.0, 255.0) / 255).toFloat(),
        )
    }

    /**
     * Ein Overlay kann nur überblenden: aus = a·Farbe + (1−a)·Bild.
     * Farbfilter (Deckkraft i) und Schwarz (Deckkraft d) werden zu einer einzigen Farbe zusammengefasst:
     * A = 1 − (1−d)(1−i), Farbe = (1−d)·i·C / A.
     * [strength] (0..1) blendet alles für sanfte Übergänge ein und aus.
     */
    fun overlayColor(kelvin: Int, intensityPct: Int, dimPct: Int, strength: Float): Int {
        val i = intensityPct / 100f * strength
        val d = dimPct / 100f * strength
        val a = 1f - (1f - d) * (1f - i)
        if (a <= 0.002f) return Color.TRANSPARENT
        val s = (1f - d) * i / a
        val c = kelvinToRgb(kelvin)
        return Color.argb(
            (a * 255).roundToInt().coerceIn(0, 255),
            (c[0] * s * 255).roundToInt().coerceIn(0, 255),
            (c[1] * s * 255).roundToInt().coerceIn(0, 255),
            (c[2] * s * 255).roundToInt().coerceIn(0, 255),
        )
    }

    /** Sonnenauf- und -untergang (Sunrise equation, Genauigkeit ~1–2 min). Null bei Polartag/-nacht. */
    fun sunTimes(date: LocalDate, lat: Double, lon: Double): Pair<Instant, Instant>? {
        val rad = Math.PI / 180
        val n = date.toEpochDay() - 10957.0 + 0.0008      // Tage seit J2000 (Mittag)
        val jStar = n - lon / 360.0
        val m = (357.5291 + 0.98560028 * jStar).mod(360.0)
        val c = 1.9148 * sin(m * rad) + 0.02 * sin(2 * m * rad) + 0.0003 * sin(3 * m * rad)
        val lambda = (m + c + 180 + 102.9372).mod(360.0)
        val jTransit = 2451545.0 + jStar + 0.0053 * sin(m * rad) - 0.0069 * sin(2 * lambda * rad)
        val decl = asin(sin(lambda * rad) * sin(23.4397 * rad))
        val cosW = (sin(-0.833 * rad) - sin(lat * rad) * sin(decl)) / (cos(lat * rad) * cos(decl))
        if (cosW < -1 || cosW > 1) return null
        val w = acos(cosW) / rad
        fun jdToInstant(jd: Double) = Instant.ofEpochMilli(((jd - 2440587.5) * 86_400_000).toLong())
        return jdToInstant(jTransit - w / 360) to jdToInstant(jTransit + w / 360)
    }

    /** Soll der Filter laut Zeitplan jetzt laufen? */
    fun scheduledActive(p: Prefs, now: ZonedDateTime = ZonedDateTime.now()): Boolean {
        if (!p.enabled) return false
        return when (p.mode) {
            Prefs.Mode.ALWAYS -> true
            Prefs.Mode.TIMES -> {
                val m = now.hour * 60 + now.minute
                val s = p.startMinute
                val e = p.endMinute
                when {
                    s == e -> true
                    s < e -> m in s until e
                    else -> m >= s || m < e
                }
            }
            Prefs.Mode.SUN -> {
                val times = sunTimes(now.toLocalDate(), p.latitude, p.longitude)
                    ?: return false
                val t = now.toInstant()
                t.isBefore(times.first) || !t.isBefore(times.second)
            }
        }
    }

    fun formatMinute(min: Int) = "%02d:%02d".format(min / 60, min % 60)

    fun formatInstant(i: Instant): String {
        val z = i.atZone(ZoneId.systemDefault())
        return "%02d:%02d".format(z.hour, z.minute)
    }
}
