package ch.augenruhe

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.time.LocalDate
import java.time.ZoneId

class SunTimesTest {
    private val zurich = ZoneId.of("Europe/Zurich")

    private fun minutes(i: java.time.Instant): Int =
        i.atZone(zurich).let { it.hour * 60 + it.minute }

    @Test
    fun bernWinter() {
        // Referenz (astral-Bibliothek): Bern 14.12. Aufgang 08:08, Untergang 16:41
        val (rise, set) = FilterMath.sunTimes(LocalDate.of(2026, 12, 14), 46.95, 7.45)!!
        assertEquals((8 * 60 + 8).toDouble(), minutes(rise).toDouble(), 3.0)
        assertEquals((16 * 60 + 41).toDouble(), minutes(set).toDouble(), 3.0)
    }

    @Test
    fun bernSummer() {
        // Referenz (astral): Bern 21.6. Aufgang 05:35, Untergang 21:28 (Sommerzeit)
        val (rise, set) = FilterMath.sunTimes(LocalDate.of(2026, 6, 21), 46.95, 7.45)!!
        assertEquals((5 * 60 + 35).toDouble(), minutes(rise).toDouble(), 3.0)
        assertEquals((21 * 60 + 28).toDouble(), minutes(set).toDouble(), 3.0)
    }

    @Test
    fun polarNight() {
        assertNull(FilterMath.sunTimes(LocalDate.of(2026, 12, 21), 78.2, 15.6))
    }
}
