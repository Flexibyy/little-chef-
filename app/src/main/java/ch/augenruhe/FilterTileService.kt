package ch.augenruhe

import android.service.quicksettings.Tile
import android.service.quicksettings.TileService

/** Schnelleinstellungs-Kachel: Filter ein/aus, ohne die App zu öffnen. */
class FilterTileService : TileService() {

    override fun onStartListening() = refresh()

    override fun onClick() {
        val p = Prefs(this)
        p.enabled = !p.enabled
        refresh()
    }

    private fun refresh() {
        val tile = qsTile ?: return
        val p = Prefs(this)
        tile.state = if (p.enabled) Tile.STATE_ACTIVE else Tile.STATE_INACTIVE
        tile.subtitle = when {
            !FilterService.running -> "Dienst aus"
            !p.enabled -> "Aus"
            FilterMath.scheduledActive(p) -> "Läuft"
            else -> "Wartet auf Zeitplan"
        }
        tile.updateTile()
    }
}
