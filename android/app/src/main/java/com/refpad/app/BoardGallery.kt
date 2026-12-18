package com.refpad.app

import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.text.TextUtils
import android.text.format.DateUtils
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.GridLayout
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import com.refpad.app.MenuCard.Header
import com.refpad.app.MenuCard.Item
import kotlin.math.max

/**
 * The board gallery: every board in the library as a card with its preview, like the canvas gallery of a
 * drawing app. Shown when RefPad starts, from the board name menu, and with Back from the board.
 * Tap a card to continue that board; long-press it for Float, Rename, Duplicate, Save as file and Delete.
 */
class BoardGallery(
    private val root: FrameLayout,
    private val controller: BoardController,
    private val host: BoardController.Host,
    /** Opens the board in the floating window over other apps. */
    private val onFloat: () -> Unit
) {
    private val ctx = root.context
    private val d = ctx.resources.displayMetrics.density
    private fun dp(v: Float) = (v * d).toInt()
    private fun dp(v: Int) = dp(v.toFloat())
    private fun color(id: Int) = ctx.getColor(id)

    private var view: FrameLayout? = null
    private var grid: GridLayout? = null
    private var subtitle: TextView? = null
    private var token = 0

    val isShowing: Boolean get() = view != null

    /** Lists the boards again when the board on screen changes (opened, renamed, a file opened…). */
    private val listener = object : DataManager.Listener {
        override fun onBoardFileChanged() = refresh()
    }
    /** Told when the gallery opens or closes (Back handling). */
    var onShowingChanged: ((Boolean) -> Unit)? = null

    /** The board RefPad already asked a name for (asked once, when you first leave it unnamed). */
    private var askedNameFor = ""

    /** [askName]: false when RefPad starts on the gallery (you didn't leave the board, the app just opened). */
    fun show(askName: Boolean = true) {
        if (view != null) return refresh()
        DataManager.saveNow()
        DataManager.saveThumbnail()
        // Leaving a board that has pictures but no name yet: ask for one (Cancel keeps "Untitled board").
        val wantName = askName && DataManager.restored && DataManager.boardName.isEmpty() && DataManager.hasContent &&
            askedNameFor != DataManager.boardId
        val (top, bottom) = insets()
        val v = FrameLayout(ctx).apply {
            setBackgroundColor(color(R.color.bg_canvas))
            isClickable = true // the board underneath gets no touches
            elevation = dp(12).toFloat() // above the bars, below menus (15dp)
        }
        val column = LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(28), top + dp(20), dp(28), 0)
        }
        // Header: title, what a board is for, and buttons
        val head = LinearLayout(ctx).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val titles = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL }
        titles.addView(TextView(ctx).apply {
            text = "Your boards"
            setTextColor(color(R.color.text_primary))
            textSize = 30f
            typeface = Typeface.create("sans-serif-black", Typeface.NORMAL)
        })
        subtitle = TextView(ctx).apply {
            text = "One mood board per project, for example one per manga series. Each one saves itself."
            setTextColor(color(R.color.text_secondary))
            textSize = 14f
            setPadding(0, dp(2), 0, 0)
        }
        titles.addView(subtitle)
        head.addView(titles, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        // The other modes are one tap away: the gallery is RefPad's home screen.
        if (Modes.isOn(ctx, DataManager.MODE_PRACTICE)) {
            head.addView(pillButton(R.drawable.ic_timer, "Practice", primary = false) {
                if (!DataManager.restored) return@pillButton
                startFresh()
                hide()
                DataManager.setMode(DataManager.MODE_PRACTICE)
            })
        }
        if (Modes.isOn(ctx, DataManager.MODE_PDF)) {
            head.addView(pillButton(R.drawable.ic_pdf, "PDF", primary = false) {
                if (!DataManager.restored) return@pillButton
                startFresh()
                hide()
                DataManager.setMode(DataManager.MODE_PDF)
                host.pickPdf(Importer.Target.VIEWER)   // a new board of its own: choose the PDF to read
            })
        }
        head.addView(pillButton(R.drawable.ic_folder, "Open file", primary = false) { host.openBoardFile() })
        // Settings: a labelled button on a tablet, just the gear on a narrow phone screen.
        if (ctx.resources.configuration.screenWidthDp >= 600) {
            head.addView(pillButton(R.drawable.ic_settings, "Settings", primary = false) { host.openSettings() })
        } else {
            head.addView(iconButton(R.drawable.ic_settings, "Settings") { host.openSettings() })
        }
        column.addView(head)

        val g = GridLayout(ctx).apply { useDefaultMargins = false }
        grid = g
        val scroll = ScrollView(ctx).apply {
            isFillViewport = true
            clipToPadding = false
            setPadding(0, dp(24), 0, bottom + dp(28))
            addView(g)
        }
        column.addView(scroll, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
        v.addView(column, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        root.addView(v, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        view = v
        DataManager.addListener(listener)
        onShowingChanged?.invoke(true)
        v.post { refresh() }
        if (wantName) {
            askedNameFor = DataManager.boardId
            host.askText("Name this board", "e.g. One Piece references", "") { text ->
                if (text.isNotBlank()) {
                    DataManager.nameBoard(BoardFiles.cleanName(text))
                    DataManager.saveNow()
                    refresh()
                }
            }
        }
    }

    fun hide() {
        val v = view ?: return
        root.removeView(v)
        DataManager.removeListener(listener)
        view = null
        grid = null
        token++
        onShowingChanged?.invoke(false)
    }

    /** Builds the screen again (after Settings: its buttons follow the modes that are on). */
    fun rebuild() {
        if (view == null) return
        hide()
        show(askName = false)
    }

    /** Lists the boards again (after a rename, delete, copy or a newly opened file). */
    fun refresh() {
        val g = grid ?: return
        val t = ++token
        BoardLibrary.list { entries ->
            if (t != token || grid !== g) return@list
            fill(g, entries)
        }
    }

    private fun fill(g: GridLayout, entries: List<BoardLibrary.Entry>) {
        g.removeAllViews()
        val avail = (g.parent as View).width.takeIf { it > 0 } ?: (root.width - dp(48))
        val gap = dp(20)
        val columns = max(2, (avail + gap) / (dp(280) + gap))
        val cardW = (avail - gap * (columns - 1)) / columns
        g.columnCount = columns
        val cards = ArrayList<View>()
        cards += newCard(cardW, cardHeight(cardW))
        // The board on screen is first: it may not be in the library yet if it has neither pictures nor a name.
        val current = DataManager.boardId
        for (e in entries.sortedByDescending { if (it.id == current) Long.MAX_VALUE else it.edited }) cards += boardCard(e, cardW)
        for ((i, c) in cards.withIndex()) {
            val lp = GridLayout.LayoutParams().apply {
                width = cardW
                height = ViewGroup.LayoutParams.WRAP_CONTENT
                if (i % columns != columns - 1) rightMargin = gap
                bottomMargin = gap
            }
            g.addView(c, lp)
        }
        subtitle?.text = if (entries.isEmpty()) "Make a board for each project, for example one per manga series. Each one saves itself."
        else "${entries.size} board${if (entries.size == 1) "" else "s"} · each saves itself · long-press a board for more"
    }

    // ---------------------------------------------------------------- Cards

    private fun cardBackground(accent: Boolean, dashed: Boolean = false) = GradientDrawable().apply {
        cornerRadius = dp(22).toFloat()
        setColor(color(if (dashed) R.color.bg_canvas else R.color.surface))
        when {
            dashed -> setStroke(dp(2), color(R.color.stroke_strong), dp(10).toFloat(), dp(7).toFloat())
            accent -> setStroke(dp(2), color(R.color.accent))
            else -> setStroke(dp(1), color(R.color.stroke))
        }
    }

    /** Preview, name and details: every card (and the New board card) is this tall. */
    private fun cardHeight(w: Int) = dp(10) + ((w - dp(20)) * 0.66f).toInt() + dp(78)

    private fun newCard(w: Int, h: Int): View {
        val c = LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            background = cardBackground(false, dashed = true)
            minimumHeight = h
            isClickable = true
            isFocusable = true
            contentDescription = "New board"
            setOnClickListener { newBoard() }
        }
        c.addView(TextView(ctx).apply {
            text = "+"
            gravity = Gravity.CENTER
            includeFontPadding = false
            textSize = 40f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(color(R.color.text_on_accent))
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(color(R.color.accent))
            }
        }, LinearLayout.LayoutParams(dp(68), dp(68)).apply { gravity = Gravity.CENTER_HORIZONTAL })
        c.addView(TextView(ctx).apply {
            text = "New board"
            gravity = Gravity.CENTER
            setTextColor(color(R.color.text_primary))
            textSize = 18f
            typeface = Typeface.DEFAULT_BOLD
            setPadding(0, dp(14), 0, 0)
        }, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { gravity = Gravity.CENTER_HORIZONTAL })
        c.addView(TextView(ctx).apply {
            text = "A mood board for a new series"
            gravity = Gravity.CENTER
            setTextColor(color(R.color.text_secondary))
            textSize = 13f
            setPadding(dp(12), dp(4), dp(12), 0)
        }, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { gravity = Gravity.CENTER_HORIZONTAL })
        return c
    }

    private fun boardCard(e: BoardLibrary.Entry, w: Int): View {
        val isCurrent = e.id == DataManager.boardId
        val c = LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
            background = cardBackground(isCurrent)
            setPadding(dp(10), dp(10), dp(10), dp(14))
            minimumHeight = cardHeight(w)
            isClickable = true
            isFocusable = true
            contentDescription = e.title
            setOnClickListener { open(e.id) }
            setOnLongClickListener { v ->
                v.performHapticFeedback(android.view.HapticFeedbackConstants.LONG_PRESS)
                showCardMenu(e, v)
                true
            }
        }
        val picW = w - dp(20)
        val picH = (picW * 0.66f).toInt()
        val pic = ImageView(ctx).apply {
            scaleType = ImageView.ScaleType.CENTER_CROP
            background = GradientDrawable().apply {
                cornerRadius = dp(14).toFloat()
                setColor(color(R.color.bg_canvas))
            }
            clipToOutline = true
        }
        c.addView(pic, LinearLayout.LayoutParams(picW, picH))
        loadThumb(e.id, pic, picW)
        c.addView(TextView(ctx).apply {
            text = e.title
            setTextColor(color(R.color.text_primary))
            textSize = 17f
            typeface = Typeface.DEFAULT_BOLD
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
            setPadding(dp(6), dp(12), dp(6), 0)
        })
        val parts = ArrayList<String>()
        parts += if (e.pictures == 1) "1 picture" else "${e.pictures} pictures"
        if (e.notes > 0) parts += if (e.notes == 1) "1 note" else "${e.notes} notes"
        if (e.poses > 0) parts += if (e.poses == 1) "1 pose" else "${e.poses} poses"
        if (e.pdfs > 0) parts += if (e.pdfs == 1) "1 PDF" else "${e.pdfs} PDFs"
        val now = System.currentTimeMillis()
        parts += if (now - e.edited < 60_000) "just now"
        else DateUtils.getRelativeTimeSpanString(e.edited, now, DateUtils.MINUTE_IN_MILLIS).toString()
        c.addView(TextView(ctx).apply {
            text = (if (isCurrent) "Open now · " else "") + parts.joinToString(" · ")
            setTextColor(color(if (isCurrent) R.color.accent else R.color.text_secondary))
            textSize = 13f
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
            setPadding(dp(6), dp(3), dp(6), 0)
        })
        return c
    }

    private fun loadThumb(id: String, into: ImageView, width: Int) {
        val t = token
        into.setImageResource(R.drawable.ic_image)
        into.scaleType = ImageView.ScaleType.CENTER
        into.setColorFilter(color(R.color.text_disabled))
        Storage.io.execute {
            val bmp = BoardLibrary.readThumb(id, width)
            into.post {
                if (t != token || bmp == null) return@post
                into.clearColorFilter()
                into.scaleType = ImageView.ScaleType.CENTER_CROP
                into.setImageBitmap(bmp)
            }
        }
    }

    private fun pillButton(icon: Int, label: String, primary: Boolean, action: () -> Unit) = TextView(ctx).apply {
        text = label
        textSize = 14f
        typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        gravity = Gravity.CENTER
        val fg = color(if (primary) R.color.text_on_accent else R.color.text_primary)
        setTextColor(fg)
        ctx.getDrawable(icon)?.mutate()?.let { dr ->
            dr.setTint(fg)
            dr.setBounds(0, 0, dp(18), dp(18))
            setCompoundDrawables(dr, null, null, null)
        }
        compoundDrawablePadding = dp(6)
        setPadding(dp(14), 0, dp(16), 0)
        background = GradientDrawable().apply {
            cornerRadius = dp(20).toFloat()
            setColor(color(if (primary) R.color.accent else R.color.surface_raised))
        }
        isClickable = true
        isFocusable = true
        layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(40)).apply { marginStart = dp(10) }
        setOnClickListener { action() }
    }

    @Suppress("unused")
    private fun iconButton(icon: Int, description: String, action: () -> Unit) = ImageButton(ctx).apply {
        setImageResource(icon)
        setColorFilter(color(R.color.text_primary))
        background = GradientDrawable().apply {
            shape = GradientDrawable.OVAL
            setColor(color(R.color.surface_raised))
        }
        contentDescription = description
        tooltipText = description
        layoutParams = LinearLayout.LayoutParams(dp(48), dp(48)).apply { marginStart = dp(10) }
        setOnClickListener { action() }
    }

    // ---------------------------------------------------------------- Actions

    private fun open(id: String, then: (() -> Unit)? = null) {
        if (!DataManager.restored) return // still reading the last board back
        DataManager.openFromLibrary(id) { ok ->
            if (!ok) return@openFromLibrary refresh()
            hide()
            then?.invoke()
        }
    }

    /** New board: an empty canvas right away. Name it with its title, or RefPad asks when you leave it. */
    private fun newBoard() {
        if (!DataManager.restored) return
        startFresh()
        DataManager.setMode(DataManager.MODE_BOARD)
        hide()
    }

    /**
     * An empty, unnamed board (the last board stays in the gallery). Practice and PDF from the gallery start
     * with one too, so pages or poses you send to the board go to a new board, not into the last one.
     */
    private fun startFresh() {
        if (DataManager.hasContent || DataManager.boardName.isNotEmpty()) DataManager.replaceBoard(emptyList(), null, "")
    }

    private fun showCardMenu(e: BoardLibrary.Entry, anchor: View) {
        val loc = IntArray(2)
        anchor.getLocationInWindow(loc)
        val rootLoc = IntArray(2)
        root.getLocationInWindow(rootLoc)
        val x = (loc[0] - rootLoc[0] + dp(12)).toFloat()
        val y = (loc[1] - rootLoc[1] + dp(40)).toFloat()
        val rows = ArrayList<MenuCard.Row>()
        rows += Header(e.title)
        rows += Item("Open", R.drawable.ic_image) { open(e.id) }
        if (host.canFloat) rows += Item("Float over other apps", R.drawable.ic_float) { open(e.id) { onFloat() } }
        rows += Item("Rename…", R.drawable.ic_note) { rename(e) }
        rows += Item("Duplicate", R.drawable.ic_copy) { duplicate(e) }
        rows += Item("Save as a .refpad file…", R.drawable.ic_export) {
            open(e.id) { host.createBoardFile(e.title) }
        }
        rows += Item("Delete board", R.drawable.ic_delete, danger = true, confirm = "Tap again – “${e.title}” is deleted for good") {
            DataManager.deleteFromLibrary(e.id) { refresh() }
        }
        controller.menu.show(x, y, rows)
    }

    private fun rename(e: BoardLibrary.Entry) {
        host.askText("Rename board", "e.g. One Piece references", e.name) { text ->
            val name = BoardFiles.cleanName(text)
            if (text.isBlank() || name == e.name) return@askText
            if (e.id == DataManager.boardId) {
                BoardFiles.rename(ctx, name)
                DataManager.saveNow()
                refresh()
            } else {
                BoardLibrary.rename(e.id, name) { refresh() }
            }
        }
    }

    private fun duplicate(e: BoardLibrary.Entry) {
        if (e.id == DataManager.boardId) DataManager.saveNow() // the copy gets the newest changes
        BoardLibrary.duplicate(e.id, "${e.title} copy") { id ->
            if (id == null) host.toast("Couldn't copy this board") else host.toast("Copied as “${e.title} copy”")
            refresh()
        }
    }

    // ---------------------------------------------------------------- Screen edges

    private fun insets(): Pair<Int, Int> {
        val i = root.rootWindowInsets ?: return dp(24) to dp(16)
        return if (Build.VERSION.SDK_INT >= 30) {
            val b = i.getInsets(android.view.WindowInsets.Type.systemBars() or android.view.WindowInsets.Type.displayCutout())
            b.top to b.bottom
        } else {
            @Suppress("DEPRECATION")
            i.systemWindowInsetTop to i.systemWindowInsetBottom
        }
    }

    @Suppress("unused")
    private val transparent = Color.TRANSPARENT
}
