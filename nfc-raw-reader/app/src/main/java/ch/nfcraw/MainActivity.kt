package ch.nfcraw

import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.nfc.NfcAdapter
import android.nfc.Tag
import android.nfc.tech.IsoDep
import android.nfc.tech.MifareClassic
import android.nfc.tech.MifareUltralight
import android.nfc.tech.Ndef
import android.nfc.tech.NdefFormatable
import android.nfc.tech.NfcA
import android.nfc.tech.NfcB
import android.nfc.tech.NfcBarcode
import android.nfc.tech.NfcF
import android.nfc.tech.NfcV
import android.nfc.tech.TagTechnology
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowInsets
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.TextView
import java.io.IOException
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.Executors

/**
 * Liest NFC-Tags im Reader-Mode und gibt alles so roh wie möglich aus:
 * UID, Protokoll-Parameter (ATQA/SAK/ATS/...), Hex-Dumps des Speichers und
 * eine Konsole, um eigene Rohbefehle (transceive) an den Tag zu senden.
 */
class MainActivity : Activity(), NfcAdapter.ReaderCallback {

    private var nfc: NfcAdapter? = null
    private val io = Executors.newSingleThreadExecutor()

    private lateinit var status: TextView
    private lateinit var logView: TextView
    private lateinit var logScroll: ScrollView
    private lateinit var skipNdef: CheckBox
    private lateinit var autoDump: CheckBox
    private lateinit var techSpinner: Spinner
    private lateinit var cmdInput: EditText

    private val log = StringBuilder()

    @Volatile private var currentTag: Tag? = null
    private var activeTech: TagTechnology? = null

    private val consoleTechs = listOf(
        "NfcA", "NfcB", "NfcF", "NfcV", "IsoDep", "MifareUltralight", "MifareClassic"
    )

    // ------------------------------------------------------------------ UI

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        nfc = NfcAdapter.getDefaultAdapter(this)
        setContentView(buildUi())
        if (nfc == null) setStatus("Dieses Gerät hat keinen NFC-Chip.", Color.RED)
        appendLog(
            "NFC Raw Reader bereit. Halte einen Tag / eine Karte an die Rückseite.\n" +
                "Hinweis: Android liefert Frames ohne CRC/Parität. Echte RF-Rohsignale\n" +
                "(Feldstärke, Modulation) sind für Apps nicht zugänglich.\n"
        )
    }

    private fun buildUi(): View {
        val dp = resources.displayMetrics.density
        fun px(v: Int) = (v * dp).toInt()

        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#101214"))
        }

        status = TextView(this).apply {
            textSize = 14f
            setPadding(px(12), px(10), px(12), px(10))
        }
        root.addView(status, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))

        val options = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(px(8), 0, px(8), 0)
        }
        skipNdef = CheckBox(this).apply {
            text = "NDEF-Check aus"
            isChecked = false
            setOnCheckedChangeListener { _, _ -> enableReader() }
        }
        autoDump = CheckBox(this).apply { text = "Speicher dumpen"; isChecked = true }
        options.addView(skipNdef)
        options.addView(autoDump)
        root.addView(options)

        val buttons = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(px(8), 0, px(8), 0)
        }
        fun btn(label: String, onClick: () -> Unit) = Button(this).apply {
            text = label
            isAllCaps = false
            setOnClickListener { onClick() }
        }.also { buttons.addView(it, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f)) }
        btn("Leeren") { log.setLength(0); logView.text = "" }
        btn("Kopieren") { copyLog() }
        btn("Teilen") { shareLog() }
        btn("NFC-Einst.") { startActivity(Intent(Settings.ACTION_NFC_SETTINGS)) }
        root.addView(buttons)

        logView = TextView(this).apply {
            typeface = Typeface.MONOSPACE
            textSize = 11f
            setTextColor(Color.parseColor("#C8E6C9"))
            setTextIsSelectable(true)
            setPadding(px(8), px(8), px(8), px(8))
            setHorizontallyScrolling(true)
        }
        val hScroll = HorizontalScrollView(this).apply { addView(logView) }
        logScroll = ScrollView(this).apply {
            setBackgroundColor(Color.BLACK)
            addView(hScroll)
        }
        root.addView(logScroll, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))

        // Rohbefehl-Konsole
        val console = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(px(4), px(4), px(4), px(4))
        }
        techSpinner = Spinner(this).apply {
            adapter = ArrayAdapter(
                this@MainActivity, android.R.layout.simple_spinner_dropdown_item, consoleTechs
            )
        }
        cmdInput = EditText(this).apply {
            hint = "Hex, z.B. 30 00"
            typeface = Typeface.MONOSPACE
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS or
                InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS
            isSingleLine = true
        }
        val send = Button(this).apply {
            text = "Senden"
            isAllCaps = false
            setOnClickListener { sendRaw() }
        }
        console.addView(techSpinner, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT))
        console.addView(cmdInput, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        console.addView(send, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT))
        root.addView(console)

        // Edge-to-edge (targetSdk 35): Systemleisten und Tastatur freihalten
        root.setOnApplyWindowInsetsListener { v, insets ->
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                val b = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime())
                v.setPadding(b.left, b.top, b.right, b.bottom)
                WindowInsets.CONSUMED
            } else {
                insets
            }
        }
        return root
    }

    private fun setStatus(text: String, color: Int) = runOnUiThread {
        status.text = text
        status.setTextColor(color)
    }

    // ------------------------------------------------------------------ Lifecycle

    override fun onResume() {
        super.onResume()
        enableReader()
    }

    override fun onPause() {
        super.onPause()
        nfc?.disableReaderMode(this)
    }

    override fun onDestroy() {
        io.shutdownNow()
        super.onDestroy()
    }

    private fun enableReader() {
        val adapter = nfc ?: return
        if (!adapter.isEnabled) {
            setStatus("NFC ist ausgeschaltet – bitte in den Einstellungen aktivieren.", Color.YELLOW)
            return
        }
        var flags = NfcAdapter.FLAG_READER_NFC_A or NfcAdapter.FLAG_READER_NFC_B or
            NfcAdapter.FLAG_READER_NFC_F or NfcAdapter.FLAG_READER_NFC_V or
            NfcAdapter.FLAG_READER_NFC_BARCODE
        if (skipNdef.isChecked) flags = flags or NfcAdapter.FLAG_READER_SKIP_NDEF_CHECK
        val extras = Bundle().apply { putInt(NfcAdapter.EXTRA_READER_PRESENCE_CHECK_DELAY, 250) }
        adapter.disableReaderMode(this)
        adapter.enableReaderMode(this, this, flags, extras)
        setStatus("Bereit – warte auf Tag (Reader-Mode A/B/F/V/Barcode)", Color.parseColor("#81C784"))
    }

    // ------------------------------------------------------------------ Tag erkannt

    override fun onTagDiscovered(tag: Tag) {
        io.execute {
            closeActive()
            currentTag = tag
            setStatus("Tag erkannt: ${hex(tag.id)}", Color.CYAN)
            val sb = StringBuilder()
            try {
                dumpTag(tag, sb)
            } catch (e: Exception) {
                sb.append("!! Abbruch: ${e.javaClass.simpleName}: ${e.message}\n")
            }
            appendLog(sb.toString())
        }
    }

    private fun dumpTag(tag: Tag, sb: StringBuilder) {
        sb.append("\n==================== TAG ${now()} ====================\n")
        sb.append("UID/ID (${tag.id.size} B): ${hex(tag.id)}\n")
        sb.append("Technologien: ${tag.techList.joinToString { it.substringAfterLast('.') }}\n")
        sb.append("Tag.toString: $tag\n")

        val techs = tag.techList.map { it.substringAfterLast('.') }.toSet()
        val dump = autoDump.isChecked

        if ("NfcA" in techs) NfcA.get(tag)?.let { t ->
            sb.append("\n[NfcA / ISO 14443-3A]\n")
            sb.append("  ATQA: ${hex(t.atqa)}   SAK: %02X\n".format(t.sak.toInt() and 0xFF))
            sb.append("  maxTransceive: ${t.maxTransceiveLength} B   timeout: ${t.timeout} ms\n")
        }
        if ("NfcB" in techs) NfcB.get(tag)?.let { t ->
            sb.append("\n[NfcB / ISO 14443-3B]\n")
            sb.append("  ApplicationData: ${hex(t.applicationData)}\n")
            sb.append("  ProtocolInfo:    ${hex(t.protocolInfo)}\n")
            sb.append("  maxTransceive: ${t.maxTransceiveLength} B\n")
        }
        if ("NfcF" in techs) NfcF.get(tag)?.let { t ->
            sb.append("\n[NfcF / FeliCa JIS 6319-4]\n")
            sb.append("  IDm (=UID):   ${hex(tag.id)}\n")
            sb.append("  PMm:          ${hex(t.manufacturer)}\n")
            sb.append("  SystemCode:   ${hex(t.systemCode)}\n")
            sb.append("  maxTransceive: ${t.maxTransceiveLength} B   timeout: ${t.timeout} ms\n")
            if (dump) dumpFelica(t, tag.id, sb)
        }
        if ("NfcV" in techs) NfcV.get(tag)?.let { t ->
            sb.append("\n[NfcV / ISO 15693]\n")
            sb.append("  DSFID: %02X   ResponseFlags: %02X\n".format(
                t.dsfId.toInt() and 0xFF, t.responseFlags.toInt() and 0xFF))
            sb.append("  maxTransceive: ${t.maxTransceiveLength} B\n")
            if (dump) dumpNfcV(t, tag.id, sb)
        }
        if ("IsoDep" in techs) IsoDep.get(tag)?.let { t ->
            sb.append("\n[IsoDep / ISO 14443-4]\n")
            t.historicalBytes?.let { sb.append("  Historical Bytes (ATS): ${hex(it)}\n") }
            t.hiLayerResponse?.let { sb.append("  HiLayerResponse (ATTRIB): ${hex(it)}\n") }
            sb.append("  Extended-Length APDU: ${t.isExtendedLengthApduSupported}   " +
                "maxTransceive: ${t.maxTransceiveLength} B\n")
            if (dump) dumpIsoDep(t, sb)
        }
        if ("MifareUltralight" in techs) {
            val t = MifareUltralight.get(tag)
            if (t != null) {
                sb.append("\n[MifareUltralight / NFC Forum Type 2]\n")
                sb.append("  Typ: ${when (t.type) {
                    MifareUltralight.TYPE_ULTRALIGHT -> "Ultralight"
                    MifareUltralight.TYPE_ULTRALIGHT_C -> "Ultralight C"
                    else -> "unbekannt"
                }}\n")
                if (dump) dumpUltralight(tag, t, sb)
            }
        } else if ("NfcA" in techs && "MifareClassic" !in techs && "IsoDep" !in techs && dump) {
            // Unbekannter Typ-2-ähnlicher Tag: trotzdem READ (0x30) versuchen
            NfcA.get(tag)?.let { dumpType2Raw(it, sb) }
        }
        if ("MifareClassic" in techs) {
            val t = MifareClassic.get(tag)
            if (t == null) {
                sb.append("\n[MifareClassic] vom NFC-Chip dieses Handys nicht unterstützt\n")
            } else {
                sb.append("\n[MifareClassic]\n")
                sb.append("  Typ: ${when (t.type) {
                    MifareClassic.TYPE_CLASSIC -> "Classic"
                    MifareClassic.TYPE_PLUS -> "Plus"
                    MifareClassic.TYPE_PRO -> "Pro"
                    else -> "unbekannt"
                }}   Grösse: ${t.size} B   Sektoren: ${t.sectorCount}   Blöcke: ${t.blockCount}\n")
                if (dump) dumpClassic(t, sb)
            }
        }
        if ("NfcBarcode" in techs) NfcBarcode.get(tag)?.let { t ->
            sb.append("\n[NfcBarcode]\n  Typ: ${t.type}\n  Barcode: ${hex(t.barcode)}\n")
        }
        if ("Ndef" in techs) Ndef.get(tag)?.let { t -> dumpNdef(t, sb) }
        if ("NdefFormatable" in techs && NdefFormatable.get(tag) != null) {
            sb.append("\n[NdefFormatable] Tag ist leer/unformatiert, kann NDEF aufnehmen\n")
        }
        sb.append("==================== ENDE ====================\n")
    }

    // ------------------------------------------------------------------ Dumps je Technologie

    private fun dumpUltralight(tag: Tag, t: MifareUltralight, sb: StringBuilder) {
        val mem = java.io.ByteArrayOutputStream()
        try {
            t.connect()
            var page = 0
            while (page < 256) {
                val data = try { t.readPages(page) } catch (e: IOException) { break }
                // readPages liefert 4 Seiten (16 B); bei Wrap-Around abbrechen
                if (page > 0 && data.contentEquals(mem.toByteArray().copyOfRange(0, 16))) break
                mem.write(data)
                page += 4
            }
        } catch (e: Exception) {
            sb.append("  Fehler: ${e.message}\n")
        } finally { safeClose(t) }
        val bytes = mem.toByteArray()
        sb.append("  Speicher (READ 0x30, ${bytes.size / 4} Seiten gelesen):\n")
        sb.append(pageDump(bytes))

        // Zusatzbefehle über NfcA (jeweils neue Verbindung, da NAK den Tag stilllegt)
        NfcA.get(tag)?.let { a ->
            rawCmd(a, "GET_VERSION", "60", sb)
            rawCmd(a, "READ_SIG", "3C00", sb)
            rawCmd(a, "READ_CNT 2", "3902", sb)
        }
    }

    private fun dumpType2Raw(a: NfcA, sb: StringBuilder) {
        sb.append("\n[NfcA Roh-READ 0x30]\n")
        val mem = java.io.ByteArrayOutputStream()
        try {
            a.connect()
            var page = 0
            while (page < 256) {
                val r = try { a.transceive(byteArrayOf(0x30, page.toByte())) } catch (e: IOException) { break }
                if (r.size < 16) break
                mem.write(r, 0, 16)
                page += 4
            }
        } catch (e: Exception) {
            sb.append("  Fehler: ${e.message}\n")
        } finally { safeClose(a) }
        val bytes = mem.toByteArray()
        if (bytes.isEmpty()) sb.append("  (keine Antwort auf READ)\n") else sb.append(pageDump(bytes))
    }

    private fun dumpClassic(t: MifareClassic, sb: StringBuilder) {
        val keys = listOf(
            "FFFFFFFFFFFF (Default)" to MifareClassic.KEY_DEFAULT,
            "A0A1A2A3A4A5 (MAD)" to MifareClassic.KEY_MIFARE_APPLICATION_DIRECTORY,
            "D3F7D3F7D3F7 (NFC Forum)" to MifareClassic.KEY_NFC_FORUM,
            "000000000000" to ByteArray(6),
        )
        try {
            t.connect()
            for (s in 0 until t.sectorCount) {
                var auth: String? = null
                for ((name, key) in keys) {
                    if (try { t.authenticateSectorWithKeyA(s, key) } catch (e: IOException) { false }) {
                        auth = "Key A $name"; break
                    }
                    if (try { t.authenticateSectorWithKeyB(s, key) } catch (e: IOException) { false }) {
                        auth = "Key B $name"; break
                    }
                }
                if (auth == null) {
                    sb.append("  Sektor %2d: keine Standard-Schlüssel passen\n".format(s))
                    continue
                }
                sb.append("  Sektor %2d ($auth):\n".format(s))
                val first = t.sectorToBlock(s)
                for (b in first until first + t.getBlockCountInSector(s)) {
                    val d = try { hex(t.readBlock(b)) } catch (e: IOException) { "-- Lesefehler --" }
                    sb.append("    Block %3d: %s\n".format(b, d))
                }
            }
        } catch (e: Exception) {
            sb.append("  Fehler: ${e.message}\n")
        } finally { safeClose(t) }
    }

    private fun dumpNfcV(t: NfcV, uid: ByteArray, sb: StringBuilder) {
        try {
            t.connect()
            // Get System Information (addressed, high data rate)
            var blocks = 64
            var blockSize = 4
            try {
                val cmd = byteArrayOf(0x22, 0x2B) + uid
                val r = t.transceive(cmd)
                sb.append("  > ${hex(cmd)}  (GET SYSTEM INFO)\n  < ${hex(r)}\n")
                if (r.isNotEmpty() && r[0].toInt() and 1 == 0 && r.size >= 10) {
                    val info = r[1].toInt()
                    var i = 10
                    if (info and 0x01 != 0) { sb.append("    DSFID: %02X\n".format(r[i])); i++ }
                    if (info and 0x02 != 0) { sb.append("    AFI:   %02X\n".format(r[i])); i++ }
                    if (info and 0x04 != 0 && r.size >= i + 2) {
                        blocks = (r[i].toInt() and 0xFF) + 1
                        blockSize = (r[i + 1].toInt() and 0x1F) + 1
                        sb.append("    Speicher: $blocks Blöcke à $blockSize B\n")
                        i += 2
                    }
                    if (info and 0x08 != 0 && r.size > i) sb.append("    IC-Ref: %02X\n".format(r[i]))
                }
            } catch (e: IOException) {
                sb.append("  GET SYSTEM INFO: keine Antwort (${e.message})\n")
            }
            sb.append("  Blöcke (READ SINGLE BLOCK 0x20, 1. Byte = Response-Flags):\n")
            for (b in 0 until minOf(blocks, 256)) {
                val cmd = byteArrayOf(0x22, 0x20) + uid + byteArrayOf(b.toByte())
                val r = try { t.transceive(cmd) } catch (e: IOException) {
                    sb.append("    Block %3d: Fehler (${e.message})\n".format(b)); break
                }
                sb.append("    Block %3d: %s\n".format(b, hex(r)))
                if (r.isNotEmpty() && r[0].toInt() and 1 != 0) break
            }
        } catch (e: Exception) {
            sb.append("  Fehler: ${e.message}\n")
        } finally { safeClose(t) }
    }

    private fun dumpFelica(t: NfcF, idm: ByteArray, sb: StringBuilder) {
        try {
            t.connect()
            val sys = t.systemCode
            fun withLen(body: ByteArray) = byteArrayOf((body.size + 1).toByte()) + body
            val polling = withLen(byteArrayOf(0x00, sys[0], sys[1], 0x01, 0x00))
            try { sendLogged(t, "POLLING (Request Code 01)", polling, sb) } catch (_: IOException) {}
            val reqSys = withLen(byteArrayOf(0x0C) + idm)
            try { sendLogged(t, "REQUEST SYSTEM CODE", reqSys, sb) } catch (_: IOException) {}
        } catch (e: Exception) {
            sb.append("  Fehler: ${e.message}\n")
        } finally { safeClose(t) }
    }

    private fun dumpIsoDep(t: IsoDep, sb: StringBuilder) {
        val apdus = listOf(
            "SELECT PPSE (2PAY.SYS.DDF01)" to "00A404000E325041592E5359532E444446303100",
            "SELECT PSE (1PAY.SYS.DDF01)" to "00A404000E315041592E5359532E444446303100",
            "SELECT NDEF-App D2760000850101" to "00A4040007D276000085010100",
            "GET CHALLENGE" to "0084000008",
        )
        try {
            t.connect()
            for ((name, apdu) in apdus) {
                try { sendLogged(t, name, unhex(apdu), sb) } catch (e: IOException) {
                    if (!t.isConnected) break
                }
            }
        } catch (e: Exception) {
            sb.append("  Fehler: ${e.message}\n")
        } finally { safeClose(t) }
    }

    private fun dumpNdef(t: Ndef, sb: StringBuilder) {
        sb.append("\n[Ndef]\n")
        sb.append("  Typ: ${t.type}   max: ${t.maxSize} B   beschreibbar: ${t.isWritable}   " +
            "sperrbar: ${t.canMakeReadOnly()}\n")
        val msg = t.cachedNdefMessage
        if (msg == null) { sb.append("  (keine NDEF-Nachricht)\n"); return }
        val raw = msg.toByteArray()
        sb.append("  NDEF-Nachricht roh (${raw.size} B):\n").append(hexDump(raw, "    "))
        msg.records.forEachIndexed { i, r ->
            sb.append("  Record $i: TNF=${r.tnf}  Type=${hex(r.type)} \"${ascii(r.type)}\"  ID=${hex(r.id)}\n")
            sb.append("    Payload (${r.payload.size} B):\n").append(hexDump(r.payload, "      "))
        }
    }

    // ------------------------------------------------------------------ Rohbefehl-Konsole

    private fun sendRaw() {
        val tag = currentTag
        if (tag == null) { appendLog("!! Noch kein Tag erkannt.\n"); return }
        val bytes = try { unhex(cmdInput.text.toString()) } catch (e: Exception) {
            appendLog("!! Ungültiger Hex-String.\n"); return
        }
        if (bytes.isEmpty()) return
        val techName = techSpinner.selectedItem as String
        io.execute {
            val sb = StringBuilder()
            try {
                val tech = obtainTech(tag, techName)
                if (tech == null) {
                    sb.append("!! $techName wird von diesem Tag nicht unterstützt.\n")
                } else {
                    if (!tech.isConnected) tech.connect()
                    sendLogged(tech, "$techName ${now()}", bytes, sb)
                }
            } catch (e: Exception) {
                sb.append("!! ${e.javaClass.simpleName}: ${e.message}\n")
                closeActive()
            }
            appendLog(sb.toString())
        }
    }

    private fun obtainTech(tag: Tag, name: String): TagTechnology? {
        activeTech?.let {
            if (it.tag == tag && it.javaClass.simpleName == name) return it
        }
        closeActive()
        val t: TagTechnology? = when (name) {
            "NfcA" -> NfcA.get(tag)
            "NfcB" -> NfcB.get(tag)
            "NfcF" -> NfcF.get(tag)
            "NfcV" -> NfcV.get(tag)
            "IsoDep" -> IsoDep.get(tag)
            "MifareUltralight" -> MifareUltralight.get(tag)
            "MifareClassic" -> MifareClassic.get(tag)
            else -> null
        }
        activeTech = t
        return t
    }

    private fun closeActive() {
        activeTech?.let { safeClose(it) }
        activeTech = null
    }

    // ------------------------------------------------------------------ transceive-Helfer

    private fun transceive(t: TagTechnology, data: ByteArray): ByteArray = when (t) {
        is NfcA -> t.transceive(data)
        is NfcB -> t.transceive(data)
        is NfcF -> t.transceive(data)
        is NfcV -> t.transceive(data)
        is IsoDep -> t.transceive(data)
        is MifareUltralight -> t.transceive(data)
        is MifareClassic -> t.transceive(data)
        else -> throw IOException("transceive nicht verfügbar")
    }

    private fun sendLogged(t: TagTechnology, label: String, cmd: ByteArray, sb: StringBuilder) {
        sb.append("  -- $label\n  > ${hex(cmd)}\n")
        val t0 = System.nanoTime()
        try {
            val r = transceive(t, cmd)
            val ms = (System.nanoTime() - t0) / 1_000_000.0
            sb.append("  < ${hex(r)}   (${r.size} B, %.1f ms)\n".format(ms))
            if (r.size > 16) sb.append(hexDump(r, "    "))
        } catch (e: IOException) {
            sb.append("  < keine/fehlerhafte Antwort: ${e.javaClass.simpleName} ${e.message ?: ""}\n")
            throw e
        }
    }

    /** Einzelbefehl auf frischer Verbindung (NfcA), Fehler werden nur protokolliert. */
    private fun rawCmd(a: NfcA, label: String, hexCmd: String, sb: StringBuilder) {
        try {
            a.connect()
            sendLogged(a, label, unhex(hexCmd), sb)
        } catch (_: Exception) {
        } finally { safeClose(a) }
    }

    private fun safeClose(t: TagTechnology) {
        try { if (t.isConnected) t.close() } catch (_: Exception) {}
    }

    // ------------------------------------------------------------------ Log / Formatierung

    private fun appendLog(text: String) = runOnUiThread {
        log.append(text)
        if (log.length > 400_000) log.delete(0, log.length - 300_000)
        logView.text = log
        logScroll.post { logScroll.fullScroll(View.FOCUS_DOWN) }
    }

    private fun copyLog() {
        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("NFC Raw", log.toString()))
        setStatus("Log in die Zwischenablage kopiert", Color.WHITE)
    }

    private fun shareLog() {
        val i = Intent(Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(Intent.EXTRA_SUBJECT, "NFC Raw Log ${now()}")
            putExtra(Intent.EXTRA_TEXT, log.toString())
        }
        startActivity(Intent.createChooser(i, "Log teilen"))
    }

    private fun now(): String = SimpleDateFormat("HH:mm:ss.SSS", Locale.ROOT).format(Date())

    private fun hex(b: ByteArray?): String =
        b?.joinToString(" ") { "%02X".format(it.toInt() and 0xFF) } ?: "–"

    private fun ascii(b: ByteArray): String =
        b.map { val c = it.toInt() and 0xFF; if (c in 0x20..0x7E) c.toChar() else '.' }.joinToString("")

    private fun unhex(s: String): ByteArray {
        val clean = s.replace(Regex("[^0-9A-Fa-f]"), "")
        require(clean.length % 2 == 0)
        return ByteArray(clean.length / 2) { clean.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
    }

    private fun hexDump(b: ByteArray, indent: String): String {
        val sb = StringBuilder()
        for (off in b.indices step 16) {
            val chunk = b.copyOfRange(off, minOf(off + 16, b.size))
            sb.append(indent).append("%04X: ".format(off))
            sb.append(hex(chunk).padEnd(47)).append("  |").append(ascii(chunk)).append("|\n")
        }
        return sb.toString()
    }

    private fun pageDump(b: ByteArray): String {
        val sb = StringBuilder()
        for (p in 0 until b.size / 4) {
            val chunk = b.copyOfRange(p * 4, p * 4 + 4)
            sb.append("    Seite %3d (0x%02X): %s  |%s|\n".format(p, p, hex(chunk), ascii(chunk)))
        }
        return sb.toString()
    }
}
