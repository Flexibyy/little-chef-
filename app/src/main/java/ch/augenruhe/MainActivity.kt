package ch.augenruhe

import android.Manifest
import android.app.Activity
import android.app.TimePickerDialog
import android.content.ComponentName
import android.content.Intent
import android.content.SharedPreferences
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationManager
import android.os.Bundle
import android.provider.Settings
import android.view.View
import android.view.WindowInsets
import android.widget.Button
import android.widget.RadioGroup
import android.widget.SeekBar
import android.widget.Switch
import android.widget.TextView
import android.widget.Toast
import java.time.LocalDate
import kotlin.math.roundToInt

class MainActivity : Activity(), SharedPreferences.OnSharedPreferenceChangeListener {

    private lateinit var p: Prefs
    private lateinit var status: TextView
    private lateinit var btnService: Button
    private lateinit var serviceHint: TextView
    private lateinit var swEnabled: Switch
    private lateinit var seekTemp: SeekBar
    private lateinit var seekIntensity: SeekBar
    private lateinit var seekDim: SeekBar
    private lateinit var lblTemp: TextView
    private lateinit var lblIntensity: TextView
    private lateinit var lblDim: TextView
    private lateinit var modeGroup: RadioGroup
    private lateinit var btnStart: Button
    private lateinit var btnEnd: Button
    private lateinit var sunInfo: TextView
    private var binding = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        p = Prefs(this)

        // Edge-to-edge: Inhalt nicht unter Status- und Navigationsleiste schieben.
        val content = findViewById<View>(R.id.content)
        val pad = content.paddingLeft
        content.setOnApplyWindowInsetsListener { v, insets ->
            val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout())
            v.setPadding(pad + bars.left, pad + bars.top, pad + bars.right, pad + bars.bottom)
            insets
        }

        status = findViewById(R.id.status)
        btnService = findViewById(R.id.btnService)
        serviceHint = findViewById(R.id.serviceHint)
        swEnabled = findViewById(R.id.swEnabled)
        seekTemp = findViewById(R.id.seekTemp)
        seekIntensity = findViewById(R.id.seekIntensity)
        seekDim = findViewById(R.id.seekDim)
        lblTemp = findViewById(R.id.lblTemp)
        lblIntensity = findViewById(R.id.lblIntensity)
        lblDim = findViewById(R.id.lblDim)
        modeGroup = findViewById(R.id.modeGroup)
        btnStart = findViewById(R.id.btnStart)
        btnEnd = findViewById(R.id.btnEnd)
        sunInfo = findViewById(R.id.sunInfo)

        btnService.setOnClickListener {
            startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
        }
        swEnabled.setOnCheckedChangeListener { _, on -> if (!binding) p.enabled = on }

        seekTemp.setOnSeekBarChangeListener(slider { p.temperature = 500 + it * 100 })
        seekIntensity.setOnSeekBarChangeListener(slider { p.intensity = it })
        seekDim.setOnSeekBarChangeListener(slider { p.dim = it })

        findViewById<Button>(R.id.presetMax).setOnClickListener { preset(500, 85, 70) }
        findViewById<Button>(R.id.presetNight).setOnClickListener { preset(1200, 70, 40) }
        findViewById<Button>(R.id.presetSoft).setOnClickListener { preset(2700, 40, 15) }

        modeGroup.setOnCheckedChangeListener { _, id ->
            if (binding) return@setOnCheckedChangeListener
            p.mode = when (id) {
                R.id.modeTimes -> Prefs.Mode.TIMES
                R.id.modeSun -> Prefs.Mode.SUN
                else -> Prefs.Mode.ALWAYS
            }
        }
        btnStart.setOnClickListener { pickTime(p.startMinute) { p.startMinute = it } }
        btnEnd.setOnClickListener { pickTime(p.endMinute) { p.endMinute = it } }
        findViewById<Button>(R.id.btnLocation).setOnClickListener { takeLocation() }
    }

    override fun onResume() {
        super.onResume()
        p.sp.registerOnSharedPreferenceChangeListener(this)
        bind()
    }

    override fun onPause() {
        super.onPause()
        p.sp.unregisterOnSharedPreferenceChangeListener(this)
    }

    override fun onSharedPreferenceChanged(sp: SharedPreferences?, key: String?) {
        if (key != Prefs.K_PREVIEW) bind()
    }

    /** UI aus den Einstellungen füllen, ohne dabei Listener auszulösen. */
    private fun bind() {
        binding = true
        val serviceOn = isServiceEnabled()
        btnService.visibility = if (serviceOn) View.GONE else View.VISIBLE
        serviceHint.visibility = btnService.visibility
        status.text = when {
            !serviceOn -> "Der Filter-Dienst ist aus. Ohne ihn kann die App nichts über den Bildschirm legen."
            !p.enabled -> "Dienst bereit, Filter ausgeschaltet."
            FilterMath.scheduledActive(p) -> "Filter läuft."
            else -> "Filter wartet auf den Zeitplan."
        }
        swEnabled.isChecked = p.enabled

        seekTemp.progress = (p.temperature - 500) / 100
        seekIntensity.progress = p.intensity
        seekDim.progress = p.dim
        val t = p.temperature
        lblTemp.text = "Farbe: ${t} K" + when {
            t <= 900 -> " (rein rot)"
            t <= 1900 -> " (rot-orange)"
            t <= 3500 -> " (bernstein)"
            else -> " (leicht warm)"
        }
        lblIntensity.text = "Filterstärke: ${p.intensity} %"
        lblDim.text = "Abdunkeln: ${p.dim} %"

        modeGroup.check(
            when (p.mode) {
                Prefs.Mode.ALWAYS -> R.id.modeAlways
                Prefs.Mode.TIMES -> R.id.modeTimes
                Prefs.Mode.SUN -> R.id.modeSun
            }
        )
        findViewById<View>(R.id.timesRow).visibility =
            if (p.mode == Prefs.Mode.TIMES) View.VISIBLE else View.GONE
        findViewById<View>(R.id.sunRow).visibility =
            if (p.mode == Prefs.Mode.SUN) View.VISIBLE else View.GONE
        btnStart.text = "Ab ${FilterMath.formatMinute(p.startMinute)}"
        btnEnd.text = "Bis ${FilterMath.formatMinute(p.endMinute)}"

        val sun = FilterMath.sunTimes(LocalDate.now(), p.latitude, p.longitude)
        sunInfo.text = "Standort %.2f, %.2f\n".format(p.latitude, p.longitude) +
            if (sun == null) "Heute kein Sonnenauf- oder -untergang (Polartag/-nacht)."
            else "Heute: Filter ab ${FilterMath.formatInstant(sun.second)}, " +
                "aus ab ${FilterMath.formatInstant(sun.first)} (Sonnenaufgang)."
        binding = false
    }

    private fun slider(onChange: (Int) -> Unit) = object : SeekBar.OnSeekBarChangeListener {
        override fun onProgressChanged(sb: SeekBar, value: Int, fromUser: Boolean) {
            if (!fromUser || binding) return
            p.previewUntil = System.currentTimeMillis() + 4000
            onChange(value)
        }
        override fun onStartTrackingTouch(sb: SeekBar) {
            p.previewUntil = System.currentTimeMillis() + 4000
        }
        override fun onStopTrackingTouch(sb: SeekBar) {}
    }

    private fun preset(kelvin: Int, intensity: Int, dim: Int) {
        p.previewUntil = System.currentTimeMillis() + 4000
        p.sp.edit()
            .putInt(Prefs.K_TEMP, kelvin)
            .putInt(Prefs.K_INTENSITY, intensity)
            .putInt(Prefs.K_DIM, dim)
            .putBoolean(Prefs.K_ENABLED, true)
            .apply()
    }

    private fun pickTime(current: Int, set: (Int) -> Unit) {
        TimePickerDialog(this, { _, h, m -> set(h * 60 + m) }, current / 60, current % 60, true).show()
    }

    private fun isServiceEnabled(): Boolean {
        val me = ComponentName(this, FilterService::class.java).flattenToString()
        val list = Settings.Secure.getString(
            contentResolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES
        ) ?: return false
        return list.split(':').any { it.equals(me, ignoreCase = true) }
    }

    // --- Standort für Sonnenzeiten ---

    private fun takeLocation() {
        if (checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.ACCESS_COARSE_LOCATION), REQ_LOCATION)
            return
        }
        val lm = getSystemService(LOCATION_SERVICE) as LocationManager
        val last = lm.getProviders(true)
            .mapNotNull { runCatching { lm.getLastKnownLocation(it) }.getOrNull() }
            .maxByOrNull { it.time }
        if (last != null) {
            storeLocation(last)
            return
        }
        val provider = when {
            lm.isProviderEnabled(LocationManager.NETWORK_PROVIDER) -> LocationManager.NETWORK_PROVIDER
            lm.isProviderEnabled(LocationManager.GPS_PROVIDER) -> LocationManager.GPS_PROVIDER
            else -> null
        }
        if (provider == null) {
            toast("Standort ist ausgeschaltet.")
            return
        }
        toast("Standort wird bestimmt …")
        lm.getCurrentLocation(provider, null, mainExecutor) { loc ->
            if (loc != null) storeLocation(loc) else toast("Kein Standort gefunden.")
        }
    }

    private fun storeLocation(loc: Location) {
        // Auf ~1 km gerundet, reicht für Sonnenzeiten. Bleibt nur auf dem Gerät.
        p.latitude = (loc.latitude * 100).roundToInt() / 100.0
        p.longitude = (loc.longitude * 100).roundToInt() / 100.0
        toast("Standort übernommen.")
    }

    override fun onRequestPermissionsResult(code: Int, perms: Array<out String>, results: IntArray) {
        if (code == REQ_LOCATION && results.firstOrNull() == PackageManager.PERMISSION_GRANTED) {
            takeLocation()
        } else if (code == REQ_LOCATION) {
            toast("Ohne Standort wird Bern verwendet.")
        }
    }

    private fun toast(s: String) = Toast.makeText(this, s, Toast.LENGTH_SHORT).show()

    companion object {
        private const val REQ_LOCATION = 1
    }
}
