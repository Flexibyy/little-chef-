package ch.augenruhe

import android.accessibilityservice.AccessibilityService
import android.animation.ValueAnimator
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.SharedPreferences
import android.graphics.PixelFormat
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.view.animation.LinearInterpolator

/**
 * Hält das Filter-Overlay. Als Bedienungshilfen-Dienst darf es TYPE_ACCESSIBILITY_OVERLAY nutzen:
 * Das liegt über Statusleiste, Benachrichtigungen und Sperrbildschirm und blockiert keine Eingaben.
 */
class FilterService : AccessibilityService(), SharedPreferences.OnSharedPreferenceChangeListener {

    private lateinit var prefs: Prefs
    private lateinit var wm: WindowManager
    private var overlay: View? = null
    private var animator: ValueAnimator? = null
    private var strength = 0f
    private var targetActive = false
    private val handler = Handler(Looper.getMainLooper())
    private val recheck = Runnable { update() }

    private val timeReceiver = object : BroadcastReceiver() {
        override fun onReceive(c: Context?, i: Intent?) = update()
    }

    override fun onServiceConnected() {
        prefs = Prefs(this)
        wm = getSystemService(WINDOW_SERVICE) as WindowManager
        prefs.sp.registerOnSharedPreferenceChangeListener(this)
        registerReceiver(timeReceiver, IntentFilter().apply {
            addAction(Intent.ACTION_TIME_TICK)
            addAction(Intent.ACTION_TIME_CHANGED)
            addAction(Intent.ACTION_TIMEZONE_CHANGED)
            addAction(Intent.ACTION_SCREEN_ON)
            addAction(Intent.ACTION_CONFIGURATION_CHANGED)
        })
        running = true
        update()
    }

    override fun onSharedPreferenceChanged(sp: SharedPreferences?, key: String?) = update()

    private fun update() {
        handler.removeCallbacks(recheck)
        val previewLeft = prefs.previewUntil - System.currentTimeMillis()
        val inPreview = previewLeft > 0
        if (inPreview) handler.postDelayed(recheck, previewLeft + 50)

        val active = FilterMath.scheduledActive(prefs) || (inPreview && prefs.enabled)
        if (active != targetActive) {
            targetActive = active
            // Vorschau sofort zeigen, sonst sanft über 1,5 s überblenden.
            animateTo(if (active) 1f else 0f, if (inPreview) 150L else 1500L)
        } else {
            applyColor()
        }
    }

    private fun animateTo(target: Float, duration: Long) {
        animator?.cancel()
        if (target > 0f) ensureOverlay()
        animator = ValueAnimator.ofFloat(strength, target).apply {
            this.duration = duration
            interpolator = LinearInterpolator()
            addUpdateListener {
                strength = it.animatedValue as Float
                applyColor()
            }
            addListener(object : android.animation.AnimatorListenerAdapter() {
                override fun onAnimationEnd(a: android.animation.Animator) {
                    if (strength <= 0f) removeOverlay()
                }
            })
            start()
        }
    }

    private fun applyColor() {
        overlay?.setBackgroundColor(
            FilterMath.overlayColor(prefs.temperature, prefs.intensity, prefs.dim, strength)
        )
    }

    private fun ensureOverlay() {
        if (overlay != null) return
        // Quadratisch in der Länge der längsten Bildschirmseite plus Rand, damit auch Drehen,
        // Navigationsleiste und Display-Ausschnitt abgedeckt sind.
        val b = wm.maximumWindowMetrics.bounds
        val size = maxOf(b.width(), b.height()) + 400
        val lp = WindowManager.LayoutParams(
            size, size,
            WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or
                WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS or
                WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED,
            PixelFormat.TRANSLUCENT,
        ).apply {
            gravity = Gravity.TOP or Gravity.START
            x = -200
            y = -200
            layoutInDisplayCutoutMode =
                WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
            fitInsetsTypes = 0
            title = "Augenruhe"
        }
        overlay = View(this).also {
            it.importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
            wm.addView(it, lp)
        }
    }

    private fun removeOverlay() {
        overlay?.let { runCatching { wm.removeView(it) } }
        overlay = null
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {}
    override fun onInterrupt() {}

    override fun onUnbind(intent: Intent?): Boolean {
        shutdown()
        return super.onUnbind(intent)
    }

    override fun onDestroy() {
        shutdown()
        super.onDestroy()
    }

    private fun shutdown() {
        if (!running) return
        running = false
        handler.removeCallbacks(recheck)
        animator?.cancel()
        runCatching { unregisterReceiver(timeReceiver) }
        prefs.sp.unregisterOnSharedPreferenceChangeListener(this)
        removeOverlay()
        strength = 0f
        targetActive = false
    }

    companion object {
        @Volatile var running = false
            private set
    }
}
