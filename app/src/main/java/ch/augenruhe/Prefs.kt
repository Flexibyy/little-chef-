package ch.augenruhe

import android.content.Context
import android.content.SharedPreferences

/** Alle Einstellungen an einem Ort. Service, Kachel und Activity lesen dieselben SharedPreferences. */
class Prefs(context: Context) {
    val sp: SharedPreferences =
        context.applicationContext.getSharedPreferences("augenruhe", Context.MODE_PRIVATE)

    var enabled: Boolean
        get() = sp.getBoolean(K_ENABLED, true)
        set(v) = sp.edit().putBoolean(K_ENABLED, v).apply()

    /** Farbtemperatur in Kelvin, 500 (rein rot) bis 6500 (neutral). */
    var temperature: Int
        get() = sp.getInt(K_TEMP, 1200)
        set(v) = sp.edit().putInt(K_TEMP, v).apply()

    /** Deckkraft des Farbfilters in Prozent, 0 bis 95. */
    var intensity: Int
        get() = sp.getInt(K_INTENSITY, 70)
        set(v) = sp.edit().putInt(K_INTENSITY, v).apply()

    /** Zusätzliche Abdunklung in Prozent, 0 bis 95. */
    var dim: Int
        get() = sp.getInt(K_DIM, 40)
        set(v) = sp.edit().putInt(K_DIM, v).apply()

    var mode: Mode
        get() = Mode.valueOf(sp.getString(K_MODE, Mode.ALWAYS.name)!!)
        set(v) = sp.edit().putString(K_MODE, v.name).apply()

    /** Minuten seit Mitternacht. */
    var startMinute: Int
        get() = sp.getInt(K_START, 20 * 60)
        set(v) = sp.edit().putInt(K_START, v).apply()

    var endMinute: Int
        get() = sp.getInt(K_END, 7 * 60)
        set(v) = sp.edit().putInt(K_END, v).apply()

    /** Standard: Bern. Wird mit "Standort übernehmen" überschrieben. */
    var latitude: Double
        get() = sp.getFloat(K_LAT, 46.95f).toDouble()
        set(v) = sp.edit().putFloat(K_LAT, v.toFloat()).apply()

    var longitude: Double
        get() = sp.getFloat(K_LON, 7.45f).toDouble()
        set(v) = sp.edit().putFloat(K_LON, v.toFloat()).apply()

    /** Bis zu diesem Zeitpunkt wird der Filter als Vorschau gezeigt, auch ausserhalb des Zeitplans. */
    var previewUntil: Long
        get() = sp.getLong(K_PREVIEW, 0L)
        set(v) = sp.edit().putLong(K_PREVIEW, v).apply()

    enum class Mode { ALWAYS, TIMES, SUN }

    companion object {
        const val K_ENABLED = "enabled"
        const val K_TEMP = "temperature"
        const val K_INTENSITY = "intensity"
        const val K_DIM = "dim"
        const val K_MODE = "mode"
        const val K_START = "start"
        const val K_END = "end"
        const val K_LAT = "lat"
        const val K_LON = "lon"
        const val K_PREVIEW = "preview_until"
    }
}
