package com.refpad.app

import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import com.refpad.app.MenuCard.Header
import com.refpad.app.MenuCard.Item
import com.refpad.app.MenuCard.Row
import kotlin.math.abs

/**
 * All the board/practice UI behaviour, shared by the full-screen app and the floating window.
 * Each screen only supplies what is different (how files are picked, extra menu entries).
 */
class BoardController(
    private val root: View,
    menuHost: FrameLayout,
    private val compact: Boolean,
    private val host: Host
) : DataManager.Listener {

    interface Host {
        fun pickImages(target: Importer.Target)
        fun pickPdf(target: Importer.Target)
        val canPickFolder: Boolean get() = false
        fun pickFolder(target: Importer.Target) {}
        /** Paste an image from the system clipboard. Returns true if one is being imported. */
        fun pasteFromSystem(): Boolean = false
        /** Screen-specific entries added near the end of the "more" menu. */
        fun extraMenuItems(): List<Item> = emptyList()
        fun toast(text: String)
        /** Lets the user pick a .refpad board file; the screen then calls [openBoard]. */
        fun openBoardFile()

        /** Opens Settings (from the boards screen). */
        fun openSettings() {}
        /** Lets the user choose where to save the board ("Save as"); the screen then calls BoardFiles.created. */
        fun createBoardFile(suggestedName: String)
        /** Asks for a line of text (for example page numbers), or several lines with [multiLine]. */
        fun askText(title: String, hint: String, initial: String, multiLine: Boolean = false, onClosed: (() -> Unit)? = null, onOk: (String) -> Unit)
        /** Lets the user choose where to save the board as a PNG picture; the screen then calls BoardExport.export. */
        fun createExportFile(suggestedName: String)
        /** Shows the practice history (poses, minutes, streak). */
        fun showHistory()
        /** Full screen only: the bottom toolbar was minimised to a circle (or brought back), so the screen can use the space. */
        fun toolbarCollapsedChanged(collapsed: Boolean) {}
        /** Full screen only: open the floating window zoomed to this picture. */
        val canFloat: Boolean get() = false
        fun floatItem(item: RefBoardItem) {}
        /** Full screen only: the gallery of all boards. */
        val hasGallery: Boolean get() = false
        fun showGallery() {}
        /** Full screen only: a folder to save pictures into, and a picture to replace one with. */
        val canPickFiles: Boolean get() = false
        fun pickSaveFolder(onPicked: (Uri) -> Unit) {}
        fun pickReplacement(onPicked: (Uri) -> Unit) {}
    }

    val canvas: RefCanvasView = root.findViewById(R.id.ref_canvas)
    val menu = MenuCard(menuHost, compact)
    private val menuHostView: View = menuHost
    private val main = Handler(Looper.getMainLooper())

    private val segBoard: TextView = root.findViewById(R.id.seg_board)
    private val segPractice: TextView = root.findViewById(R.id.seg_practice)
    private val segPdf: TextView = root.findViewById(R.id.seg_pdf)
    private val boardTools: View = root.findViewById(R.id.board_tools)
    private val practiceTools: View = root.findViewById(R.id.practice_tools)
    private val pdfTools: View = root.findViewById(R.id.pdf_tools)
    private val pdfChooseTools: View = root.findViewById(R.id.pdf_choose_tools)
    private val tvChooseCount: TextView = root.findViewById(R.id.tv_choose_count)
    /** Board name in the top bar (full screen only). */
    private val tvTitle: TextView? = root.findViewById(R.id.tv_app_title)
    val viewer: PdfViewerView = root.findViewById(R.id.pdf_viewer)
    private val tvPdfPage: TextView = root.findViewById(R.id.tv_pdf_page)
    private val hud: View = root.findViewById(R.id.hud_card)
    private val tvCountdown: TextView = root.findViewById(R.id.tv_countdown)
    private val tvPose: TextView = root.findViewById(R.id.tv_pose_counter)
    private val pbTimer: ProgressBar = root.findViewById(R.id.pb_timer)
    private val statusChip: View = root.findViewById(R.id.status_chip)
    private val statusSpinner: View = root.findViewById(R.id.status_spinner)
    private val tvStatus: TextView = root.findViewById(R.id.tv_status)
    private val btnUndo: View = root.findViewById(R.id.btn_undo)
    private val btnPlay: ImageButton = root.findViewById(R.id.btn_play)
    private val btnInterval: TextView = root.findViewById(R.id.btn_interval)
    /** Work on any selected item (picture or note). */
    private val selectionTools: List<View> = listOf(R.id.btn_copy, R.id.btn_delete).map { root.findViewById(it) }
    /** Work on a selected picture only. */
    private val pictureTools: List<View> = listOf(R.id.btn_flip, R.id.btn_bw, R.id.btn_rotate).map { root.findViewById(it) }
    private val btnBoardUndo: View = root.findViewById(R.id.btn_b_undo)
    private val btnBoardRedo: View = root.findViewById(R.id.btn_b_redo)
    private val btnCrop: View = root.findViewById(R.id.btn_crop)
    private val btnPicker: View = root.findViewById(R.id.btn_picker)
    private val btnDraw: View? = root.findViewById(R.id.btn_draw)
    /** The last drawing choices (tool, colour, thickness); kept while RefPad runs. */
    private var inkTool = RefCanvasView.InkTool("pen", android.graphics.Color.parseColor("#FACC15"), 5f)
    private val btnLockBoard: View? = root.findViewById(R.id.btn_lock_board)
    private val btnClass: View = root.findViewById(R.id.btn_class)
    private val btnMemory: View = root.findViewById(R.id.btn_memory)
    private val btnSpread: View = root.findViewById(R.id.btn_pdf_spread)
    private val btnPages: View = root.findViewById(R.id.btn_pdf_pages)
    private val btnSearch: View = root.findViewById(R.id.btn_pdf_search)
    private val btnSnip: View = root.findViewById(R.id.btn_pdf_snip)
    private val btnBookmark: View = root.findViewById(R.id.btn_pdf_bookmark)
    private val btnPaste: View = root.findViewById(R.id.btn_paste)
    private val btnArrange: View = root.findViewById(R.id.btn_arrange)
    private val btnFit: View = root.findViewById(R.id.btn_fit)

    // Full-screen empty state (absent in the floating window)
    private val emptyCard: View? = root.findViewById(R.id.empty_card)
    private val emptyIcon: ImageView? = root.findViewById(R.id.empty_icon)
    private val emptyTitle: TextView? = root.findViewById(R.id.empty_title)
    private val emptyBody: TextView? = root.findViewById(R.id.empty_body)
    private val emptyPrimary: TextView? = root.findViewById(R.id.empty_primary)
    private val emptySecondary: TextView? = root.findViewById(R.id.empty_secondary)
    private val emptyTertiary: TextView? = root.findViewById(R.id.empty_tertiary)
    private val emptyLink: TextView? = root.findViewById(R.id.empty_link)
    // Floating-window empty hint
    private val emptyHint: TextView? = root.findViewById(R.id.empty_hint)

    private val timerListener: () -> Unit = { updateTimer() }

    /** Full-screen app on a phone-sized screen (the floating window has its own compact layout). */
    private val narrowPhone = !compact && root.resources.configuration.smallestScreenWidthDp < 600

    // "Picture deleted · UNDO" message after a delete or clearing the board
    private var undoText: String? = null
    private var undoVersion = -1
    private val hideUndo = Runnable { undoText = null; updateStatus() }

    init {
        wireToolbar()
        wireCanvas()
    }

    // ---------------------------------------------------------------- Adaptive toolbars

    private val toolbars = ArrayList<AdaptiveToolbar>()

    /** The "More" button used to open the overflow; menus opened from hidden tools anchor here. */
    private var overflowAnchor: View? = null

    private val toolIcons = mapOf(
        R.id.btn_arrange to R.drawable.ic_arrange, R.id.btn_copy to R.drawable.ic_copy,
        R.id.btn_paste to R.drawable.ic_paste, R.id.btn_fit to R.drawable.ic_fit,
        R.id.btn_rotate to R.drawable.ic_rotate, R.id.btn_bw to R.drawable.ic_bw,
        R.id.btn_flip to R.drawable.ic_flip, R.id.btn_delete to R.drawable.ic_delete,
        R.id.btn_p_add to R.drawable.ic_add, R.id.btn_p_bw to R.drawable.ic_bw,
        R.id.btn_p_flip to R.drawable.ic_flip, R.id.btn_interval to R.drawable.ic_timer,
        R.id.btn_pdf_practice to R.drawable.ic_timer, R.id.btn_pdf_to_board to R.drawable.ic_image,
        R.id.btn_pdf_recent to R.drawable.ic_history, R.id.btn_pdf_fit to R.drawable.ic_fit,
        R.id.btn_pdf_open to R.drawable.ic_pdf,
        R.id.btn_choose_all to R.drawable.ic_arrange, R.id.btn_choose_none to R.drawable.ic_reset,
        R.id.btn_choose_pages to R.drawable.ic_pdf,
        R.id.btn_b_undo to R.drawable.ic_undo, R.id.btn_b_redo to R.drawable.ic_redo,
        R.id.btn_crop to R.drawable.ic_crop, R.id.btn_note to R.drawable.ic_note, R.id.btn_draw to R.drawable.ic_draw,
        R.id.btn_picker to R.drawable.ic_picker, R.id.btn_class to R.drawable.ic_class,
        R.id.btn_lock_board to R.drawable.ic_lock,
        R.id.btn_memory to R.drawable.ic_memory,
        R.id.btn_pdf_spread to R.drawable.ic_spread, R.id.btn_pdf_pages to R.drawable.ic_pages,
        R.id.btn_pdf_search to R.drawable.ic_search, R.id.btn_pdf_snip to R.drawable.ic_snip,
        R.id.btn_pdf_bookmark to R.drawable.ic_bookmark
    )

    init {
        setupAdaptiveToolbars() // after the fields above are ready
    }

    // ---------------------------------------------------------------- Minimising the toolbar to a circle (full screen)

    private val toolbarView: View? = root.findViewById(R.id.toolbar)
    private val toolbarBubble: View? = root.findViewById(R.id.toolbar_bubble)
    private val prefs = root.context.getSharedPreferences("refpad", android.content.Context.MODE_PRIVATE)

    init {
        canvas.boardLocked = prefs.getBoolean("board_locked", false)
        btnLockBoard?.isSelected = canvas.boardLocked
        canvas.snap = prefs.getBoolean("snap_grid", false)
    }
    var toolbarCollapsed = false
        private set

    init {
        if (toolbarBubble != null && toolbarView != null) {
            for (id in intArrayOf(R.id.btn_board_hide, R.id.btn_practice_hide, R.id.btn_pdf_hide)) {
                root.findViewById<View>(id)?.setOnClickListener { setToolbarCollapsed(true) }
            }
            toolbarBubble.setOnClickListener { setToolbarCollapsed(false) }
            toolbarBubble.setOnLongClickListener {
                it.performHapticFeedback(android.view.HapticFeedbackConstants.LONG_PRESS)
                showToolsGrid(it)
                true
            }
            if (prefs.getBoolean("toolbar_hidden", false)) root.post { setToolbarCollapsed(true) }
        }
    }

    fun setToolbarCollapsed(collapsed: Boolean) {
        val bar = toolbarView ?: return
        val bubble = toolbarBubble ?: return
        if (collapsed == toolbarCollapsed && bar.visibility == (if (collapsed) View.GONE else View.VISIBLE)) return
        toolbarCollapsed = collapsed
        prefs.edit().putBoolean("toolbar_hidden", collapsed).apply()
        bar.visibility = if (collapsed) View.GONE else View.VISIBLE
        bubble.visibility = if (collapsed) View.VISIBLE else View.GONE
        if (!collapsed) root.post { toolbars.forEach { it.update(force = true) } }
        host.toolbarCollapsedChanged(collapsed)
    }

    /** Long-press on the circle: every tool of the current screen as a grid of icons. */
    private fun showToolsGrid(anchor: View) {
        val row = when (DataManager.mode) {
            DataManager.MODE_PRACTICE -> R.id.practice_tools
            DataManager.MODE_PDF -> R.id.pdf_tools
            else -> R.id.board_tools
        }
        val line = (root.findViewById<View>(row) as? ViewGroup)?.getChildAt(0) as? ViewGroup ?: return
        val items = ArrayList<Item>()
        for (i in 0 until line.childCount) {
            val v = line.getChildAt(i)
            if (v.id == View.NO_ID || v.id in intArrayOf(R.id.btn_board_more, R.id.btn_practice_more, R.id.btn_pdf_more,
                    R.id.btn_board_hide, R.id.btn_practice_hide, R.id.btn_pdf_hide, R.id.tv_pdf_page,
                    R.id.btn_board_grip, R.id.btn_practice_grip, R.id.btn_pdf_grip)) continue
            if (v.id == R.id.btn_pdf_search && !PdfSearch.supported) continue
            val label = ((v as? TextView)?.text ?: v.contentDescription ?: "").toString()
            val icon = toolIcons[v.id] ?: when (v.id) {
                R.id.btn_add_image -> R.drawable.ic_image
                R.id.btn_add_pdf -> R.drawable.ic_pdf
                R.id.btn_prev -> R.drawable.ic_prev
                R.id.btn_next -> R.drawable.ic_next
                R.id.btn_play -> if (PracticeTimer.running) R.drawable.ic_pause else R.drawable.ic_play
                R.id.btn_pdf_prev -> R.drawable.ic_page_up
                R.id.btn_pdf_next -> R.drawable.ic_page_down
                else -> R.drawable.ic_more
            }
            val name = if (v.id == R.id.btn_play) (if (PracticeTimer.running) "Pause" else "Play") else label
            items += Item(name, icon, danger = v.id == R.id.btn_delete, enabled = v.isEnabled) { v.performClick() }
        }
        items += Item("Show bar", R.drawable.ic_tools_show) { setToolbarCollapsed(false) }
        val (x, y) = anchorBelow(anchor)
        menu.show(x, y - dp(8f) - menuHostView.height / 2f, listOf(MenuCard.Grid(items, columns = 5)))
    }

    private fun dp(v: Float) = v * root.resources.displayMetrics.density

    // ---------------------------------------------------------------- Toolbar on the bottom, left or right (full screen)

    companion object {
        const val SIDE_BOTTOM = 0
        const val SIDE_LEFT = 1
        const val SIDE_RIGHT = 2
    }

    var toolbarSide = SIDE_BOTTOM
        private set
    private val toolRows: List<LinearLayout> = listOf(R.id.board_tools, R.id.practice_tools, R.id.pdf_tools, R.id.pdf_choose_tools)
        .mapNotNull { (root.findViewById<View>(it) as? ViewGroup)?.getChildAt(0) as? LinearLayout }
    private val grips: List<View> = listOf(R.id.btn_board_grip, R.id.btn_practice_grip, R.id.btn_pdf_grip)
        .mapNotNull { root.findViewById(it) }

    init {
        if (toolbarView != null && grips.isNotEmpty()) {
            toolbarSide = prefs.getInt("toolbar_side", SIDE_BOTTOM).coerceIn(SIDE_BOTTOM, SIDE_RIGHT)
            for (g in grips) setupGrip(g)
            root.post { applyToolbarSide() }
        }
    }

    /** Puts the toolbar on [side] (and remembers it); Settings and dragging the handle both use this. */
    fun setToolbarSide(side: Int) {
        if (toolbarView == null) return
        toolbarSide = side.coerceIn(SIDE_BOTTOM, SIDE_RIGHT)
        prefs.edit().putInt("toolbar_side", toolbarSide).apply()
        applyToolbarSide()
    }

    /** Reads the side again (after Settings changed it). */
    fun reloadToolbarSide() {
        if (toolbarView == null || grips.isEmpty()) return
        val side = prefs.getInt("toolbar_side", SIDE_BOTTOM).coerceIn(SIDE_BOTTOM, SIDE_RIGHT)
        if (side != toolbarSide) setToolbarSide(side)
    }

    private fun applyToolbarSide() {
        val bar = toolbarView ?: return
        val upright = toolbarSide != SIDE_BOTTOM
        val d = root.resources.displayMetrics.density
        for (row in toolRows) {
            row.orientation = if (upright) LinearLayout.VERTICAL else LinearLayout.HORIZONTAL
            row.gravity = if (upright) android.view.Gravity.CENTER_HORIZONTAL else android.view.Gravity.CENTER_VERTICAL
            for (i in 0 until row.childCount) {
                val c = row.getChildAt(i)
                val lp = c.layoutParams as? ViewGroup.MarginLayoutParams ?: continue
                if (c.javaClass == View::class.java && c.id == View.NO_ID) {
                    // Separators: a short line across the bar.
                    lp.width = ((if (upright) 28 else 1) * d).toInt()
                    lp.height = ((if (upright) 1 else 28) * d).toInt()
                    val m = (6 * d).toInt()
                    lp.setMargins(if (upright) 0 else m, if (upright) m else 0, if (upright) 0 else m, if (upright) m else 0)
                    c.layoutParams = lp
                }
            }
        }
        for (g in grips) {
            g.layoutParams = g.layoutParams.apply {
                width = ((if (upright) 58 else 26) * d).toInt()
                height = ((if (upright) 26 else 58) * d).toInt()
            }
            g.rotation = if (upright) 90f else 0f
        }
        (bar.layoutParams as? android.widget.FrameLayout.LayoutParams)?.let {
            it.gravity = when (toolbarSide) {
                SIDE_LEFT -> android.view.Gravity.START or android.view.Gravity.CENTER_VERTICAL
                SIDE_RIGHT -> android.view.Gravity.END or android.view.Gravity.CENTER_VERTICAL
                else -> android.view.Gravity.BOTTOM or android.view.Gravity.CENTER_HORIZONTAL
            }
            bar.layoutParams = it
        }
        host.toolbarCollapsedChanged(toolbarCollapsed)
        root.post { toolbars.forEach { it.update(force = true) } }
    }

    /** Drag the handle: the toolbar follows the finger and snaps to the left, the right or the bottom. */
    @android.annotation.SuppressLint("ClickableViewAccessibility")
    private fun setupGrip(grip: View) {
        var startX = 0f
        var startY = 0f
        var moved = false
        grip.setOnTouchListener { _, e ->
            val bar = toolbarView ?: return@setOnTouchListener false
            when (e.actionMasked) {
                android.view.MotionEvent.ACTION_DOWN -> {
                    startX = e.rawX; startY = e.rawY; moved = false
                    bar.animate().cancel()
                    // The toolbar row scrolls sideways; the handle must win, so no parent may take this touch.
                    grip.parent.requestDisallowInterceptTouchEvent(true)
                }
                android.view.MotionEvent.ACTION_MOVE -> {
                    grip.parent.requestDisallowInterceptTouchEvent(true)
                    val dx = e.rawX - startX
                    val dy = e.rawY - startY
                    if (!moved && Math.hypot(dx.toDouble(), dy.toDouble()) > 12 * root.resources.displayMetrics.density) moved = true
                    if (moved) {
                        bar.translationX = dx
                        bar.translationY = dy
                        bar.alpha = 0.85f
                    }
                }
                android.view.MotionEvent.ACTION_UP, android.view.MotionEvent.ACTION_CANCEL -> {
                    bar.alpha = 1f
                    if (!moved) {
                        if (e.actionMasked == android.view.MotionEvent.ACTION_UP) host.toast("Drag this handle to move the toolbar to the left, the right or the bottom")
                    } else {
                        val w = root.width.toFloat()
                        val side = when {
                            e.rawX < w * 0.3f -> SIDE_LEFT
                            e.rawX > w * 0.7f -> SIDE_RIGHT
                            else -> SIDE_BOTTOM
                        }
                        bar.translationX = 0f
                        bar.translationY = 0f
                        setToolbarSide(side)
                    }
                }
            }
            true
        }
    }

    private fun setupAdaptiveToolbars() {
        // Not offered on this Android version: take it off the toolbar so fitting it never shows it again.
        if (!PdfSearch.supported) (btnSearch.parent as? ViewGroup)?.removeView(btnSearch)
        fun views(vararg ids: Int) = ids.toList().mapNotNull { root.findViewById<View>(it) }
        // Least important first: these are the first to move into "More" when space runs out.
        toolbars += AdaptiveToolbar(
            boardTools as android.widget.HorizontalScrollView, root.findViewById(R.id.btn_board_more),
            views(R.id.btn_arrange, R.id.btn_b_redo, R.id.btn_copy, R.id.btn_paste, R.id.btn_note, R.id.btn_picker, R.id.btn_draw,
                R.id.btn_fit, R.id.btn_rotate, R.id.btn_bw, R.id.btn_crop, R.id.btn_flip, R.id.btn_b_undo, R.id.btn_delete,
                R.id.btn_lock_board),
            ::toolbarWidth, ::showOverflow, { toolbarSide != SIDE_BOTTOM }
        )
        toolbars += AdaptiveToolbar(
            practiceTools as android.widget.HorizontalScrollView, root.findViewById(R.id.btn_practice_more),
            views(R.id.btn_p_add, R.id.btn_memory, R.id.btn_p_bw, R.id.btn_p_flip, R.id.btn_class, R.id.btn_interval),
            ::toolbarWidth, ::showOverflow, { toolbarSide != SIDE_BOTTOM }
        )
        toolbars += AdaptiveToolbar(
            pdfTools as android.widget.HorizontalScrollView, root.findViewById(R.id.btn_pdf_more),
            views(R.id.btn_pdf_practice, R.id.btn_pdf_to_board, R.id.btn_pdf_spread, R.id.btn_pdf_bookmark, R.id.btn_pdf_pages,
                R.id.btn_pdf_recent, R.id.btn_pdf_search, R.id.btn_pdf_snip, R.id.btn_pdf_fit, R.id.btn_pdf_open),
            ::toolbarWidth, ::showOverflow, { toolbarSide != SIDE_BOTTOM }
        )
        toolbars += AdaptiveToolbar(
            pdfChooseTools as android.widget.HorizontalScrollView, root.findViewById(R.id.btn_choose_more),
            views(R.id.btn_choose_none, R.id.btn_choose_pages, R.id.btn_choose_all),
            ::toolbarWidth, ::showOverflow, { toolbarSide != SIDE_BOTTOM }
        )
        // Re-fit whenever the screen or window changes width (rotation, split screen, resizing).
        root.addOnLayoutChangeListener { _, l, _, r, _, ol, _, or_, _ ->
            if (r - l != or_ - ol) root.post { toolbars.forEach { it.update() } }
        }
        root.post { toolbars.forEach { it.update(force = true) } }
    }

    /** Width a toolbar row may use. */
    private fun toolbarWidth(): Int {
        val bar = boardTools.parent as View
        if (!compact && toolbarSide != SIDE_BOTTOM) {
            // Standing on the left or right: the room is the screen height between the top bar and the bottom.
            val lp = bar.layoutParams as ViewGroup.MarginLayoutParams
            return root.height - lp.topMargin - lp.bottomMargin - bar.paddingTop - bar.paddingBottom
        }
        return if (compact) {
            // Floating window: toolbars span the window.
            bar.width - bar.paddingLeft - bar.paddingRight
        } else {
            // Full screen: the toolbar pill is centred, so use the screen width minus its margins.
            val lp = bar.layoutParams as ViewGroup.MarginLayoutParams
            root.width - lp.leftMargin - lp.rightMargin - bar.paddingLeft - bar.paddingRight
        }
    }

    private fun showOverflow(anchor: View, hidden: List<View>) {
        overflowAnchor = anchor
        val (x, y) = anchorBelow(anchor)
        val rows = hidden.map { v ->
            val label = ((v as? TextView)?.text ?: v.contentDescription ?: "").toString()
            MenuCard.Item(
                if (v.isSelected) "$label  ✓" else label, toolIcons[v.id] ?: R.drawable.ic_more,
                danger = v.id == R.id.btn_delete, enabled = v.isEnabled
            ) { v.performClick() }
        }
        menu.show(x, y, rows)
    }

    fun attach() {
        DataManager.addListener(this)
        PracticeTimer.addListener(timerListener)
        AppUpdater.addListener(updateListener)
        applyModeVisibility()
        refreshAll()
    }

    /** Shows only the modes turned on in Settings; if the one on screen is off, the first one that is on opens. */
    fun applyModeVisibility() {
        val ctx = root.context
        segBoard.visibility = if (Modes.isOn(ctx, DataManager.MODE_BOARD)) View.VISIBLE else View.GONE
        segPractice.visibility = if (Modes.isOn(ctx, DataManager.MODE_PRACTICE)) View.VISIBLE else View.GONE
        segPdf.visibility = if (Modes.isOn(ctx, DataManager.MODE_PDF)) View.VISIBLE else View.GONE
        if (DataManager.restored && !Modes.isOn(ctx, DataManager.mode)) DataManager.setMode(Modes.first(ctx))
    }

    fun detach() {
        DataManager.removeListener(this)
        PracticeTimer.removeListener(timerListener)
        AppUpdater.removeListener(updateListener)
        menu.dismiss()
    }

    // ---------------------------------------------------------------- Update dot on ⋮

    private val btnMore: ImageView? = root.findViewById<View>(R.id.btn_more) as? ImageView
    private val moreTint = btnMore?.imageTintList
    private val updateListener: () -> Unit = { updateBadge() }

    /** A yellow dot on ⋮ while a new RefPad is waiting (Settings shows it too). */
    private fun updateBadge() {
        val b = btnMore ?: return
        val waiting = AppUpdater.availableVersion(root.context) != null
        if (b.tag == waiting) return
        b.tag = waiting
        if (waiting) {
            b.setImageResource(R.drawable.ic_more_badge)
            b.imageTintList = null
        } else {
            b.setImageResource(R.drawable.ic_more)
            b.imageTintList = moreTint
        }
    }

    // ---------------------------------------------------------------- Wiring

    private fun click(id: Int, action: (View) -> Unit) {
        root.findViewById<View>(id)?.setOnClickListener { action(it) }
    }

    private fun wireToolbar() {
        segBoard.setOnClickListener { DataManager.setMode(DataManager.MODE_BOARD) }
        segPractice.setOnClickListener { DataManager.setMode(DataManager.MODE_PRACTICE) }
        segPdf.setOnClickListener { DataManager.setMode(DataManager.MODE_PDF) }

        // PDF reader
        click(R.id.btn_pdf_open) { host.pickPdf(Importer.Target.VIEWER) }
        click(R.id.btn_pdf_recent) { showRecentMenu(it) }
        click(R.id.btn_pdf_prev) { viewer.prevPage() }
        click(R.id.btn_pdf_next) { viewer.nextPage() }
        click(R.id.btn_pdf_fit) { viewer.toggleFit() }
        click(R.id.btn_pdf_to_board) { showToBoardMenu(it) }
        click(R.id.btn_pdf_practice) { practiseFrom(viewer.currentPage) }
        click(R.id.btn_pdf_spread) { viewer.setSpread(!viewer.spread) }
        click(R.id.btn_pdf_pages) { viewer.setStripShown(!viewer.stripShown) }
        click(R.id.btn_pdf_search) { openSearch() }
        click(R.id.btn_pdf_snip) { toggleSnip() }
        click(R.id.btn_pdf_bookmark) { toggleBookmark(viewer.currentPage) }
        // Android's PDF engine can search text from Android 15 on; older versions don't show the button.
        click(R.id.btn_add) { showAddMenu(it) }
        click(R.id.btn_more) { showMoreMenu(it) }

        // Board
        click(R.id.btn_add_image) { host.pickImages(Importer.Target.BOARD) }
        click(R.id.btn_add_pdf) { host.pickPdf(Importer.Target.BOARD) }
        click(R.id.btn_flip) { editSelected { it.flipped = !it.flipped } }
        click(R.id.btn_bw) { editSelected { it.grayscale = !it.grayscale } }
        click(R.id.btn_rotate) { editSelected { it.rotateCW() } }
        click(R.id.btn_copy) { copySelected() }
        click(R.id.btn_paste) { paste(null, null) }
        click(R.id.btn_delete) { canvas.selectedItem?.let { deleteItem(it) } }
        click(R.id.btn_arrange) { DataManager.autoArrange() }
        click(R.id.btn_fit) { canvas.fitAll() }
        click(R.id.btn_b_undo) { undo() }
        click(R.id.btn_b_redo) { redo() }
        click(R.id.btn_crop) { toggleCrop() }
        click(R.id.btn_note) { addNote(null) }
        click(R.id.btn_draw) { showDrawMenu() }
        click(R.id.btn_picker) { togglePicker() }
        click(R.id.btn_lock_board) { toggleBoardLock() }
        btnUndo.setOnClickListener {
            val stop = DataManager.statusStop
            if (DataManager.status != null && stop != null) stop() else undoFromMessage()
        }

        // Choosing PDF pages for the board
        click(R.id.btn_choose_cancel) { stopChoosing() }
        click(R.id.btn_choose_all) { viewer.chooseAll(true) }
        click(R.id.btn_choose_none) { viewer.chooseAll(false) }
        click(R.id.btn_choose_pages) { askPageNumbers() }
        click(R.id.btn_choose_add) { addChosenPages() }

        // Board files
        tvTitle?.setOnClickListener { showBoardFileMenu(it) }

        // Practice
        btnInterval.setOnClickListener { if (PracticeTimer.plan != null) showClassMenu(it) else PracticeTimer.cycleInterval() }
        click(R.id.btn_prev) { PracticeTimer.previous() }
        click(R.id.btn_next) { PracticeTimer.next() }
        click(R.id.btn_class) { showClassMenu(it) }
        click(R.id.btn_memory) { toggleMemory() }
        btnPlay.setOnClickListener {
            if (DataManager.practice.isEmpty()) host.toast("Add a PDF or images to practice with first")
            else PracticeTimer.toggle()
        }
        click(R.id.btn_p_flip) { DataManager.togglePracticeFlip() }
        click(R.id.btn_p_bw) { DataManager.togglePracticeGrayscale() }
        click(R.id.btn_p_add) { showAddMenu(it, practiceOnly = true) }

        emptyHint?.setOnClickListener { showAddMenu(it, practiceOnly = DataManager.mode == DataManager.MODE_PRACTICE) }
    }

    private fun wireCanvas() {
        canvas.onTouchStarted = { if (menu.isShowing) menu.dismiss() }
        canvas.onSelectionChanged = { updateSelectionTools() }
        canvas.onItemLongPressed = { item, x, y ->
            when {
                item.isInk -> showInkMenu(item, x, y)
                item.isNote -> showNoteMenu(item, x, y)
                else -> showItemMenu(item, x, y)
            }
        }
        canvas.onBoxSelected = { items, x, y -> showGroupMenu(items, x, y) }
        canvas.onNoteDoubleTapped = { editNote(it) }
        canvas.onNoteBoxTapped = { item, line -> editItem(item) { it.note = Notes.toggle(it.note, line) } }
        canvas.onNoteLinkTapped = { url -> openLink(url) }
        canvas.onInkDrawn = { item ->
            DataManager.items.add(item)
            DataManager.boardChanged()   // every stroke is its own undo step
        }
        canvas.onToolChanged = { updateSelectionTools() }
        canvas.onColorPicked = { colorPicked(it) }
        canvas.onCanvasLongPressed = { x, y ->
            if (DataManager.mode == DataManager.MODE_BOARD) showBoardMenu(x, y, pasteAt = canvas.boardPointAt(x, y))
            else showPracticeMenu(x, y)
        }
        viewer.onTouchStarted = { if (menu.isShowing) menu.dismiss() }
        viewer.onPageChanged = { page, count ->
            tvPdfPage.setTextIfChanged("${viewer.pageLabel(page)} / $count")
            updatePdfTools()
        }
        viewer.onToolsChanged = { updatePdfTools() }
        viewer.onSnipped = { page, frac ->
            DataManager.currentDoc?.let { Importer.regionToBoard(root.context, it, page, frac) }
        }
        viewer.onLongPressed = { x, y, page -> showPdfMenu(x, y, page) }
        viewer.onChosenChanged = { n -> updateChooseCount(n) }
    }

    // ---------------------------------------------------------------- DataManager.Listener

    override fun onBoardChanged() {
        updateEmptyState()
        updateSegments()
        updateSelectionTools()
    }

    override fun onPracticeChanged() {
        updateEmptyState()
        updateSegments()
        updateTimer()
    }

    override fun onModeChanged() {
        menu.dismiss()
        if (DataManager.mode != DataManager.MODE_PDF) closeSearch()
        updateMode()
        updateEmptyState()
        updateTimer()
    }

    override fun onStatusChanged() = updateStatus()

    override fun onBoardFileChanged() = updateTitle()

    override fun onChoosePages(doc: ViewerDoc) {
        val ctx = root.context
        val n = doc.pageCount
        val first = minOf(20, n)
        main.post {
            val (x, y) = centre()
            menu.show(x, y, listOf(
                Header("“${doc.title}” has $n pages"),
                Item("Add all $n pages to the board", R.drawable.ic_arrange) {
                    Importer.pagesToBoard(ctx, doc, (0 until n).toList())
                },
                Item("Add the first $first pages", R.drawable.ic_image) {
                    Importer.pagesToBoard(ctx, doc, (0 until first).toList())
                },
                Item("Type page numbers…", R.drawable.ic_pdf) {
                    host.askText("Pages to add", "e.g. 1-5, 8, 12-20", "1-$first") { text ->
                        val pages = parsePages(text, n)
                        if (pages.isNullOrEmpty()) host.toast("Type page numbers between 1 and $n, like 1-5, 8, 12-20")
                        else Importer.pagesToBoard(ctx, doc, pages)
                    }
                },
                Item("Pick pages by looking at them…", R.drawable.ic_pages) {
                    DataManager.openDoc(doc)
                    viewer.startChoosing(all = false)
                    updateMode()
                    host.toast("Tap pages to choose them, then tap Add")
                }
            ))
        }
    }

    override fun onDocsChanged() {
        if (searchDoc != null && searchDoc !== DataManager.currentDoc) closeSearch()
        updatePdfTools()
        updateEmptyState()
        if (DataManager.docs.isEmpty()) tvPdfPage.text = "-" else viewer.reportPage()
    }

    // ---------------------------------------------------------------- UI updates

    private fun refreshAll() {
        updateBadge()
        updatePdfTools()
        updateTitle()
        updateMode()
        updateSegments()
        updateEmptyState()
        updateSelectionTools()
        updateTimer()
        updateStatus()
    }

    private fun updateMode() {
        val mode = DataManager.mode
        segBoard.isSelected = mode == DataManager.MODE_BOARD
        segPractice.isSelected = mode == DataManager.MODE_PRACTICE
        segPdf.isSelected = mode == DataManager.MODE_PDF
        boardTools.visibility = if (mode == DataManager.MODE_BOARD) View.VISIBLE else View.GONE
        practiceTools.visibility = if (mode == DataManager.MODE_PRACTICE) View.VISIBLE else View.GONE
        if (mode != DataManager.MODE_PDF) viewer.stopChoosing()
        val choosing = mode == DataManager.MODE_PDF && viewer.choosing
        pdfTools.visibility = if (mode == DataManager.MODE_PDF && !choosing) View.VISIBLE else View.GONE
        pdfChooseTools.visibility = if (choosing) View.VISIBLE else View.GONE
        if (choosing) toolbars.forEach { it.update(force = true) }
        canvas.visibility = if (mode == DataManager.MODE_PDF) View.GONE else View.VISIBLE
        viewer.visibility = if (mode == DataManager.MODE_PDF) View.VISIBLE else View.GONE
        if (mode == DataManager.MODE_PDF) viewer.reportPage()
    }

    private fun updateSegments() {
        if (compact || narrowPhone) return // no room for counts on small screens
        val b = DataManager.items.size
        val p = DataManager.practice.size
        segBoard.setTextIfChanged(if (b > 0) "Board  $b" else "Board")
        segPractice.setTextIfChanged(if (p > 0) "Practice  $p" else "Practice")
    }

    private fun updateSelectionTools() {
        val sel = canvas.selectedItem
        for (v in selectionTools) v.isEnabled = sel != null
        val picture = sel != null && !sel.isNote
        for (v in pictureTools) v.isEnabled = picture
        btnPaste.isEnabled = DataManager.clipboard != null || !compact
        val hasItems = DataManager.items.isNotEmpty()
        btnArrange.isEnabled = hasItems
        btnFit.isEnabled = hasItems
        btnBoardUndo.isEnabled = DataManager.canUndo
        btnBoardRedo.isEnabled = DataManager.canRedo
        val cropping = canvas.cropItem != null
        btnCrop.isEnabled = picture || cropping
        btnCrop.isSelected = cropping
        btnPicker.isEnabled = hasItems || canvas.picking
        btnPicker.isSelected = canvas.picking
        btnLockBoard?.isSelected = canvas.boardLocked
        btnDraw?.isSelected = canvas.drawTool != null
    }

    /** Lock board: drag and pinch only move and zoom the board, so pictures can't be moved by accident. */
    private fun toggleBoardLock() {
        if (canvas.cropItem != null) canvas.finishCrop()
        canvas.boardLocked = !canvas.boardLocked
        prefs.edit().putBoolean("board_locked", canvas.boardLocked).apply()
        updateSelectionTools()
        host.toast(if (canvas.boardLocked) "Board locked: drag to move, pinch to zoom. Tap Lock again to unlock"
                   else "Board unlocked")
    }

    private fun updateTimer() {
        val practice = DataManager.mode == DataManager.MODE_PRACTICE
        val n = DataManager.practice.size
        val showHud = if (practice && n > 0) View.VISIBLE else View.GONE
        if (hud.visibility != showHud) hud.visibility = showHud
        if (pbTimer.visibility != showHud) pbTimer.visibility = showHud
        btnInterval.setTextIfChanged(PracticeTimer.label)
        btnClass.isSelected = PracticeTimer.plan != null
        btnMemory.isSelected = PracticeTimer.memory
        val playIcon = if (PracticeTimer.running) R.drawable.ic_pause else R.drawable.ic_play
        if (btnPlay.tag != playIcon) {
            btnPlay.tag = playIcon
            btnPlay.setImageResource(playIcon)
        }
        if (n == 0) return
        tvCountdown.setTextIfChanged(PracticeTimer.text)
        val i = DataManager.practiceIndex + 1
        val plan = PracticeTimer.plan
        tvPose.setTextIfChanged(
            when {
                plan != null -> if (compact) "${PracticeTimer.planPos + 1}/${plan.size}" else "Class ${PracticeTimer.planPos + 1} of ${plan.size}"
                PracticeTimer.covered -> if (compact) "Memory" else "Draw from memory"
                compact -> "$i/$n"
                else -> "Pose $i of $n"
            }
        )
        pbTimer.progress = PracticeTimer.progress
        tvCountdown.alpha = if (PracticeTimer.running) 1f else 0.55f
    }

    private fun updateStatus() {
        val status = DataManager.status
        when {
            status != null -> {
                statusChip.visibility = View.VISIBLE
                statusSpinner.visibility = View.VISIBLE
                val canStop = DataManager.statusStop != null
                btnUndo.visibility = if (canStop) View.VISIBLE else View.GONE
                if (canStop) (btnUndo as? TextView)?.setTextIfChanged("STOP")
                tvStatus.setTextIfChanged(status)
            }
            undoText != null -> {
                statusChip.visibility = View.VISIBLE
                statusSpinner.visibility = View.GONE
                btnUndo.visibility = View.VISIBLE
                (btnUndo as? TextView)?.setTextIfChanged(root.context.getString(R.string.undo))
                tvStatus.setTextIfChanged(undoText ?: "")
            }
            else -> statusChip.visibility = View.GONE
        }
    }

    private fun updateEmptyState() {
        val restored = DataManager.restored
        val mode = DataManager.mode
        val practice = mode == DataManager.MODE_PRACTICE
        val pdf = mode == DataManager.MODE_PDF
        val empty = restored && when (mode) {
            DataManager.MODE_PRACTICE -> DataManager.practice.isEmpty()
            DataManager.MODE_PDF -> DataManager.docs.isEmpty()
            else -> DataManager.items.isEmpty()
        }

        emptyHint?.let {
            it.visibility = if (empty) View.VISIBLE else View.GONE
            it.text = when {
                pdf -> "Tap to open a PDF to read"
                practice -> "Add a PDF or images\nto practise with"
                else -> "Tap to add images or a PDF\nor long-press for more"
            }
        }

        val card = emptyCard ?: return
        card.visibility = if (empty) View.VISIBLE else View.GONE
        if (!empty) return
        if (pdf) {
            emptyIcon?.setImageResource(R.drawable.ic_pdf)
            emptyTitle?.text = "Read a PDF"
            emptyBody?.text = "Open art books, tutorials and comics. Pages load as you scroll, so even very large books stay light and smooth."
            emptyPrimary?.text = "Open a PDF"
            emptyPrimary?.setOnClickListener { host.pickPdf(Importer.Target.VIEWER) }
            emptySecondary?.text = "Back to board"
            emptySecondary?.setOnClickListener { DataManager.setMode(DataManager.MODE_BOARD) }
            emptyTertiary?.visibility = View.GONE
            emptyLink?.text = "Practise with a PDF instead"
            emptyLink?.setOnClickListener { host.pickPdf(Importer.Target.PRACTICE) }
        } else if (practice) {
            emptyIcon?.setImageResource(R.drawable.ic_timer)
            emptyTitle?.text = "Nothing to practise yet"
            emptyBody?.text = "Open a PDF art book or pick images. Each pose stays up for the time you choose, then moves on by itself."
            emptyPrimary?.text = "Open a PDF art book"
            emptyPrimary?.setOnClickListener { host.pickPdf(Importer.Target.PRACTICE) }
            emptySecondary?.text = "Add images"
            emptySecondary?.setOnClickListener { host.pickImages(Importer.Target.PRACTICE) }
            emptyTertiary?.visibility = View.VISIBLE
            emptyTertiary?.text = "Use board images"
            emptyTertiary?.isEnabled = DataManager.items.isNotEmpty()
            emptyTertiary?.alpha = if (DataManager.items.isNotEmpty()) 1f else 0.4f
            emptyTertiary?.setOnClickListener { DataManager.practiceWithBoardImages() }
            emptyLink?.text = "Back to the board"
            emptyLink?.setOnClickListener { DataManager.setMode(DataManager.MODE_BOARD) }
        } else {
            emptyIcon?.setImageResource(R.drawable.ic_image)
            emptyTitle?.text = "Your board is empty"
            emptyBody?.text = "Add images or a PDF art book, then float the board over your drawing app."
            emptyPrimary?.text = "Add images"
            emptyPrimary?.setOnClickListener { host.pickImages(Importer.Target.BOARD) }
            emptySecondary?.text = "Open PDF"
            emptySecondary?.setOnClickListener { host.pickPdf(Importer.Target.BOARD) }
            emptyTertiary?.visibility = if (host.canPickFolder) View.VISIBLE else View.GONE
            emptyTertiary?.text = "Import folder"
            emptyTertiary?.isEnabled = true
            emptyTertiary?.alpha = 1f
            emptyTertiary?.setOnClickListener { host.pickFolder(Importer.Target.BOARD) }
            emptyLink?.text = "Open a saved board"
            emptyLink?.setOnClickListener { host.openBoardFile() }
        }
    }

    // ---------------------------------------------------------------- Actions

    private fun editSelected(change: (RefBoardItem) -> Unit) {
        val item = canvas.selectedItem
        if (item == null) {
            host.toast("Tap a picture first")
            return
        }
        change(item)
        DataManager.boardChanged()
    }

    /** Changes [item] (looked up again, in case undo replaced it meanwhile). */
    private fun editItem(item: RefBoardItem, change: (RefBoardItem) -> Unit) {
        val it = DataManager.items.firstOrNull { i -> i.id == item.id } ?: return
        change(it)
        DataManager.boardChanged()
    }

    private fun undo() {
        canvas.finishCrop()
        if (!DataManager.undo()) host.toast("Nothing to undo")
    }

    private fun redo() {
        canvas.finishCrop()
        if (!DataManager.redo()) host.toast("Nothing to redo")
    }

    private fun copySelected() {
        val item = canvas.selectedItem ?: return host.toast("Tap a picture first")
        DataManager.clipboard = item.duplicate()
        updateSelectionTools()
        host.toast(if (item.isInk) "Drawing copied" else if (item.isNote) "Note copied" else "Picture copied")
    }

    /** Pastes our own copied picture or note, or falls back to a picture on the system clipboard. */
    private fun paste(boardX: Float?, boardY: Float?) {
        val clip = DataManager.clipboard
        if (clip != null) {
            val (cx, cy) = if (boardX != null && boardY != null) boardX to boardY else canvas.boardCenter()
            val item = DataManager.addItem(clip.duplicate(), cx + if (boardX == null) 30f else 0f, cy + if (boardY == null) 30f else 0f)
            canvas.select(item)
            return
        }
        if (!host.pasteFromSystem()) host.toast("Nothing to paste – copy a picture first")
    }

    private fun deleteItem(item: RefBoardItem) {
        if (canvas.cropItem === item) canvas.finishCrop()
        DataManager.removeItem(item)
        showUndo(if (item.isInk) "Drawing deleted" else if (item.isNote) "Note deleted" else "Picture deleted")
    }

    /** Shows a message with UNDO for a few seconds. */
    private fun showUndo(text: String) {
        undoText = text
        undoVersion = DataManager.boardVersion
        main.removeCallbacks(hideUndo)
        main.postDelayed(hideUndo, 6000)
        updateStatus()
    }

    private fun undoFromMessage() {
        if (undoText == null) return
        undoText = null
        main.removeCallbacks(hideUndo)
        // Only if nothing else changed since (otherwise UNDO would take back something else).
        if (DataManager.boardVersion == undoVersion) DataManager.undo()
        updateStatus()
    }

    private fun sendToPractice(item: RefBoardItem) {
        val image = item.image ?: return
        DataManager.addPoses(listOf(Pose.Image(image)), jumpToFirst = true)
        DataManager.setMode(DataManager.MODE_PRACTICE)
    }

    // ---------------------------------------------------------------- Crop, colour picker, notes

    private fun toggleCrop() {
        if (canvas.cropItem != null) {
            canvas.finishCrop()
            return
        }
        val item = canvas.selectedItem
        if (item == null || item.isNote) return host.toast("Tap a picture first")
        startCrop(item)
    }

    private fun startCrop(item: RefBoardItem) {
        if (item.locked) editItem(item) { it.locked = false }
        val it = DataManager.items.firstOrNull { i -> i.id == item.id } ?: return
        canvas.startCrop(it)
        host.toast("Drag the edges to crop · tap outside or Crop to finish")
    }

    private fun togglePicker() {
        if (canvas.picking) {
            canvas.setPicking(false)
            return
        }
        if (DataManager.items.isEmpty()) return host.toast("Add a picture first")
        canvas.setPicking(true)
        host.toast("Touch a picture and slide to the colour, then lift your finger")
    }

    private fun colorPicked(color: Int) {
        val hex = Looks.hex(color)
        try {
            val cm = root.context.getSystemService(android.content.ClipboardManager::class.java)
            cm?.setPrimaryClip(android.content.ClipData.newPlainText("Colour", hex))
        } catch (e: Exception) {
            // the clipboard isn't essential
        }
        DataManager.toast(Looks.describe(color) + "  ·  copied")
    }

    /** A new note in the middle of the view (or at a long-pressed spot). */
    private fun addNote(at: Pair<Float, Float>?) {
        host.askText("New note", "Type your note  ·  **bold**  ·  [ ] checklist  ·  links work", "", multiLine = true) { text ->
            if (text.isBlank()) return@askText
            val (cx, cy) = at ?: canvas.boardCenter()
            val note = RefBoardItem.newNote(text.trimEnd(), cx, cy)
            DataManager.addItem(note, cx, cy)
            canvas.select(note)
        }
    }

    private fun editNote(item: RefBoardItem) {
        host.askText("Edit note", "Type your note  ·  **bold**  ·  [ ] checklist  ·  links work", item.note, multiLine = true) { text ->
            val it = DataManager.items.firstOrNull { i -> i.id == item.id } ?: return@askText
            if (text.isBlank()) {
                deleteItem(it)
                return@askText
            }
            val left = it.x
            val top = it.y
            it.note = text.trimEnd()
            it.sizeNote()
            it.x = left
            it.y = top
            DataManager.boardChanged()
        }
    }

    /** A small menu of choices; the current one is ticked. */
    private fun choose(x: Float, y: Float, title: String, options: List<Pair<String, Boolean>>, icon: Int, onChosen: (Int) -> Unit) {
        val rows = ArrayList<Row>()
        rows += Header(title)
        for ((i, o) in options.withIndex()) rows += Item(if (o.second) "${o.first}  ✓" else o.first, icon) { onChosen(i) }
        main.post { menu.show(x, y, rows) }
    }

    // ---------------------------------------------------------------- Practice: class, memory, history

    private fun showClassMenu(anchor: View) {
        val (x, y) = anchorBelow(anchor)
        showClassMenuAt(x, y)
    }

    private fun showClassMenuAt(x: Float, y: Float) {
        val rows = ArrayList<Row>()
        val plan = PracticeTimer.plan
        rows += Header(if (plan != null) "${PracticeTimer.planName} · pose ${PracticeTimer.planPos + 1} of ${plan.size}" else "Timed class")
        if (plan != null) rows += Item("Stop the class", R.drawable.ic_close) { PracticeTimer.stopClass() }
        for ((name, text) in PracticeTimer.CLASSES) {
            rows += Item(name, R.drawable.ic_class) { startClass(text, name) }
        }
        rows += Item("Your own class…", R.drawable.ic_class) {
            host.askText("Your own class", "e.g. 10x30s, 5x1m, 2x5m", PracticeTimer.lastCustomPlan.ifEmpty { "10x30s, 5x1m, 2x5m" }) { text ->
                if (PracticeTimer.parsePlan(text) == null) {
                    host.toast("Type poses like 10x30s, 5x1m, 2x5m")
                } else {
                    PracticeTimer.lastCustomPlan = text.trim()
                    startClass(text, "Your class")
                }
            }
        }
        rows += Item(if (PracticeTimer.memory) "Memory mode  ✓" else "Memory mode", R.drawable.ic_memory) { toggleMemory() }
        rows += Item("Practice history", R.drawable.ic_chart) { host.showHistory() }
        menu.show(x, y, rows)
    }

    private fun startClass(planText: String, name: String) {
        val plan = PracticeTimer.parsePlan(planText) ?: return
        if (DataManager.practice.isEmpty() && !DataManager.practiceWithBoardImages()) {
            host.toast("Add a PDF or pictures to practise with first")
            return
        }
        DataManager.setMode(DataManager.MODE_PRACTICE)
        PracticeTimer.startClass(plan, name)
        host.toast("$name · ${plan.size} poses · ${PracticeTimer.planText(plan)}")
    }

    private fun toggleMemory() {
        val on = !PracticeTimer.memory
        PracticeTimer.setMemory(on)
        host.toast(if (on) "Memory mode: each pose hides when its time is up – draw it from memory" else "Memory mode off")
    }

    // ---------------------------------------------------------------- Menus

    /** Position of [v]'s bottom-left corner inside the menu host. */
    private fun anchorBelow(view: View): Pair<Float, Float> {
        // A tool hidden in the "More" menu has no position of its own; anchor to the More button instead.
        val v = if (view.isShown) view else overflowAnchor ?: view
        val a = IntArray(2)
        val h = IntArray(2)
        v.getLocationInWindow(a)
        menuHostView.getLocationInWindow(h)
        return (a[0] - h[0]).toFloat() + v.width / 2f to (a[1] - h[1]).toFloat() + v.height
    }

    private fun showAddMenu(anchor: View, practiceOnly: Boolean = false) {
        val (x, y) = anchorBelow(anchor)
        val rows = ArrayList<Row>()
        if (!practiceOnly) {
            rows += Header("Add to board")
            rows += Item("Images", R.drawable.ic_image) { host.pickImages(Importer.Target.BOARD) }
            rows += Item("PDF pages", R.drawable.ic_pdf) { host.pickPdf(Importer.Target.BOARD) }
            if (host.canPickFolder) rows += Item("Folder of images", R.drawable.ic_folder) { host.pickFolder(Importer.Target.BOARD) }
            rows += Item("Sample poses", R.drawable.ic_sparkle) { Importer.loadSamples() }
        }
        rows += Header("Add to practice")
        rows += Item("PDF art book (every page)", R.drawable.ic_pdf) { host.pickPdf(Importer.Target.PRACTICE) }
        rows += Item("Images", R.drawable.ic_image) { host.pickImages(Importer.Target.PRACTICE) }
        rows += Item("Use board images", R.drawable.ic_arrange, enabled = DataManager.items.isNotEmpty()) {
            DataManager.practiceWithBoardImages()
            DataManager.setMode(DataManager.MODE_PRACTICE)
        }
        if (!practiceOnly) {
            rows += Header("Read")
            rows += Item("Open a PDF to read", R.drawable.ic_pdf) { host.pickPdf(Importer.Target.VIEWER) }
        }
        menu.show(x, y, rows)
    }

    private fun showMoreMenu(anchor: View) {
        val (x, y) = anchorBelow(anchor)
        when (DataManager.mode) {
            DataManager.MODE_BOARD -> showBoardMenu(x, y, pasteAt = null)
            DataManager.MODE_PRACTICE -> showPracticeMenu(x, y)
            else -> showPdfMenu(x, y, viewer.currentPage)
        }
    }

    private fun pageToBoard(page: Int) {
        val doc = DataManager.currentDoc ?: return host.toast("Open a PDF first")
        Importer.pageToBoard(root.context, doc, page)
    }

    private fun practiseFrom(page: Int) {
        val doc = DataManager.currentDoc ?: return host.toast("Open a PDF first")
        DataManager.practiceDoc(doc, page)
    }

    private fun showPdfMenu(x: Float, y: Float, page: Int) {
        val doc = DataManager.currentDoc
        val rows = ArrayList<Row>()
        rows += Header(doc?.title ?: "PDF")
        if (doc != null) {
            rows += Item("Add page ${page + 1} to the board", R.drawable.ic_image) { pageToBoard(page) }
            rows += Item("Add pages to the board…", R.drawable.ic_image) { startChoosing(listOf(page)) }
            rows += Item("Practise from page ${page + 1}", R.drawable.ic_timer) { practiseFrom(page) }
        }
        rows += Item("Open another PDF", R.drawable.ic_pdf) { host.pickPdf(Importer.Target.VIEWER) }
        if (doc != null) {
            rows += Item(if (viewer.spread) "Two pages side by side  ✓" else "Two pages side by side", R.drawable.ic_spread) {
                viewer.setSpread(!viewer.spread)
            }
            rows += Item(if (viewer.stripShown) "Page list  ✓" else "Page list", R.drawable.ic_pages) { viewer.setStripShown(!viewer.stripShown) }
            if (PdfSearch.supported) rows += Item("Find text…", R.drawable.ic_search) { openSearch() }
            rows += Item("Snip part of a page to the board", R.drawable.ic_snip) { toggleSnip() }
            rows += Item(if (viewer.isBookmarked(page)) "Remove bookmark (page ${page + 1})" else "Bookmark page ${page + 1}", R.drawable.ic_bookmark) {
                toggleBookmark(page)
            }
            if (doc.bookmarks.isNotEmpty()) {
                rows += Header("Bookmarks")
                for (b in doc.bookmarks.take(5)) rows += Item("Page ${b + 1}", R.drawable.ic_bookmark) { viewer.goToPage(b) }
            }
            rows += Item("Remove from recent", R.drawable.ic_delete, danger = true, confirm = "Tap again to remove") {
                DataManager.removeDoc(doc)
            }
        }
        rows += host.extraMenuItems()
        menu.show(x, y, rows)
    }

    private fun showRecentMenu(anchor: View) {
        val (x, y) = anchorBelow(anchor)
        val rows = ArrayList<Row>()
        rows += Header("Recent PDFs")
        if (DataManager.docs.isEmpty()) {
            rows += Item("Nothing opened yet", R.drawable.ic_history, enabled = false) {}
        }
        for ((i, d) in DataManager.docs.withIndex()) {
            val label = if (i == 0) "${d.title}  (open)" else d.title
            rows += Item(label, R.drawable.ic_pdf, enabled = i != 0) { DataManager.openDoc(d) }
        }
        rows += Item("Open a PDF…", R.drawable.ic_add) { host.pickPdf(Importer.Target.VIEWER) }
        menu.show(x, y, rows)
    }

    private fun showItemMenu(item: RefBoardItem, x: Float, y: Float) {
        val rows = ArrayList<Row>()
        rows += Header("Picture")
        // The toolbar has these; when it is minimised they are here as a compact row of icons instead.
        if (toolbarCollapsed) {
            rows += MenuCard.Grid(listOf(
                Item("Copy", R.drawable.ic_copy) { copySelected() },
                Item("Flip", R.drawable.ic_flip) { editItem(item) { it.flipped = !it.flipped } },
                Item("Rotate", R.drawable.ic_rotate) { editItem(item) { it.rotateCW() } },
                Item("Crop", R.drawable.ic_crop) { startCrop(item) },
                Item("B&W", R.drawable.ic_bw) { editItem(item) { it.grayscale = !it.grayscale } },
                Item("Delete", R.drawable.ic_delete, danger = true) { deleteItem(item) }
            ), columns = 6)
        }
        // Turning: two fingers on the selected picture turn it too.
        rows += MenuCard.Grid(listOfNotNull(
            Item("Left 90°", R.drawable.ic_rotate_left) { editItem(item) { it.rotateCCW() } },
            Item("Left 15°", R.drawable.ic_rotate_left) { editItem(item) { it.turnBy(-15f) } },
            Item("Right 15°", R.drawable.ic_rotate) { editItem(item) { it.turnBy(15f) } },
            Item("Flip ↕", R.drawable.ic_flip) { editItem(item) { it.flipUpsideDown() } },
            if (item.angle != 0f) Item("Straight", R.drawable.ic_reset) { editItem(item) { it.angle = 0f } } else null
        ), columns = 5)
        item.image?.let { img -> Gifs.player(img.fileName) {} }?.let { pl ->
            fun fmt(s: Float) = if (s == s.toInt().toFloat()) "${s.toInt()}" else "$s"
            rows += MenuCard.Grid(listOf(
                Item(if (pl.paused) "Play" else "Pause", if (pl.paused) R.drawable.ic_play else R.drawable.ic_pause) {
                    pl.toggle(); canvas.invalidate()
                },
                Item("Step back", R.drawable.ic_prev) { pl.step(-Gifs.STEP_MS); canvas.invalidate() },
                Item("Step on", R.drawable.ic_next) { pl.step(Gifs.STEP_MS); canvas.invalidate() },
                Item("Speed ${fmt(pl.speed)}×", R.drawable.ic_timer) {
                    val opts = listOf(0.25f, 0.5f, 1f, 1.5f, 2f)
                    choose(x, y, "Animation speed", opts.map { "${fmt(it)}×" to (it == pl.speed) }, R.drawable.ic_timer) { i ->
                        pl.changeSpeed(opts[i]); canvas.invalidate()
                    }
                }
            ), columns = 4)
        }
        if (item.crop != null) rows += Item("Show the whole picture", R.drawable.ic_fit) { editItem(item) { it.applyCrop(null) } }
        rows += Item("Picture info", R.drawable.ic_info) { showPictureInfo(item, x, y) }
        if (item.group.isNotEmpty()) rows += Item("Ungroup", R.drawable.ic_group) { ungroup(item) }
        rows += Item(if (item.values > 0) "Value steps (${item.values})…" else "Value steps…", R.drawable.ic_values) {
            val opts = listOf(0, 2, 3, 4, 5)
            choose(x, y, "Value steps", opts.map { (if (it == 0) "Off" else "$it greys") to (it == item.values) }, R.drawable.ic_values) { i ->
                editItem(item) { it.values = opts[i] }
            }
        }
        rows += Item(if (item.blur) "Squint (blur)  ✓" else "Squint (blur)", R.drawable.ic_squint) { editItem(item) { it.blur = !it.blur } }
        rows += Item(if (item.grid > 0) "Grid (${item.grid}×${item.grid})…" else "Grid…", R.drawable.ic_grid) {
            val opts = listOf(0, 2, 3, 4, 6, 8)
            choose(x, y, "Grid over the picture", opts.map { (if (it == 0) "Off" else "$it × $it") to (it == item.grid) }, R.drawable.ic_grid) { i ->
                editItem(item) { it.grid = opts[i] }
            }
        }
        rows += Item("Opacity (${Math.round(item.opacity * 100)}%)…", R.drawable.ic_opacity) { chooseOpacity(item, x, y) }
        rows += Item(if (item.locked) "Unlock" else "Lock in place", R.drawable.ic_lock) { editItem(item) { it.locked = !it.locked } }
        if (host.canFloat) rows += Item("Float this picture", R.drawable.ic_pin) { host.floatItem(item) }
        rows += Item("Send to practice", R.drawable.ic_timer) { sendToPractice(item) }
        rows += Item("Zoom to this picture", R.drawable.ic_zoom) { canvas.fitItem(item) }
        rows += Item("Reset size, rotation and looks", R.drawable.ic_reset) { editItem(item) { it.resetTransforms() } }
        menu.show(x, y, rows)
    }

    /** The tools for several pictures (picked with Select several, or the whole board). */
    private fun showGroupMenu(items: List<RefBoardItem>, x: Float, y: Float, whole: Boolean = false) {
        if (items.isEmpty()) return host.toast("No pictures in the box")
        canvas.multiSelection = if (whole) emptyList() else items
        fun act(f: () -> Unit) = { f(); DataManager.boardChanged(); canvas.multiSelection = emptyList() }
        val aspect = canvas.width.toFloat() / canvas.height.coerceAtLeast(1)
        val pics = items.filter { !it.isNote }
        val rows = ArrayList<Row>()
        rows += Header(if (whole) "Whole board" else "${items.size} picked")
        rows += MenuCard.Grid(listOf(
            Item("In rows", R.drawable.ic_arrange, action = act { BoardLayout.arrange(items, aspect, "rows") }),
            Item("Packed", R.drawable.ic_arrange, action = act { BoardLayout.arrange(items, aspect, "packed") }),
            Item("By name", R.drawable.ic_arrange, action = act { BoardLayout.arrange(items, aspect, "name") }),
            Item("Random", R.drawable.ic_arrange, action = act { BoardLayout.arrange(items, aspect, "random") })
        ), columns = 4)
        rows += MenuCard.Grid(listOf(
            Item("Same height", R.drawable.ic_fit, action = act { BoardLayout.sameSize(items, "height") }),
            Item("Same width", R.drawable.ic_fit, action = act { BoardLayout.sameSize(items, "width") }),
            Item("Same size", R.drawable.ic_fit, action = act { BoardLayout.sameSize(items, "size") })
        ), columns = 3)
        rows += MenuCard.Grid(listOf(
            Item("Left", R.drawable.ic_arrange, action = act { BoardLayout.align(items, "left") }),
            Item("Right", R.drawable.ic_arrange, action = act { BoardLayout.align(items, "right") }),
            Item("Top", R.drawable.ic_arrange, action = act { BoardLayout.align(items, "top") }),
            Item("Bottom", R.drawable.ic_arrange, action = act { BoardLayout.align(items, "bottom") }),
            Item("Column", R.drawable.ic_arrange, action = act { BoardLayout.align(items, "hcenter") }),
            Item("Row", R.drawable.ic_arrange, action = act { BoardLayout.align(items, "vcenter") }),
            Item("Spread →", R.drawable.ic_arrange, action = act { BoardLayout.spread(items, "x") }),
            Item("Spread ↓", R.drawable.ic_arrange, action = act { BoardLayout.spread(items, "y") })
        ), columns = 4)
        if (host.canPickFiles && pics.isNotEmpty()) {
            rows += Item("Save ${if (pics.size == 1) "this picture" else "${pics.size} pictures"} to a folder…", R.drawable.ic_export) {
                canvas.multiSelection = emptyList()
                host.pickSaveFolder { uri -> savePictures(uri, pics) }
            }
        }
        if (!whole && items.size >= 2) {
            rows += Item("Group (move and select together)", R.drawable.ic_group) {
                canvas.multiSelection = emptyList()
                val gid = "%08x".format(kotlin.random.Random.nextInt())
                for (i in items) i.group = gid
                DataManager.boardChanged()
                host.toast("Grouped ${items.size} · long-press one to ungroup")
            }
        }
        if (!whole && items.any { it.group.isNotEmpty() }) {
            rows += Item("Ungroup", R.drawable.ic_group) {
                canvas.multiSelection = emptyList()
                for (i in items) i.group = ""
                canvas.select(canvas.selectedItem)
                DataManager.boardChanged()
                host.toast("Ungrouped")
            }
        }
        if (!whole) {
            rows += Item("Delete ${items.size}", R.drawable.ic_delete, danger = true, confirm = "Tap again to delete them") {
                canvas.multiSelection = emptyList()
                DataManager.items.removeAll(items.toSet())
                DataManager.boardChanged()
                showUndo("Deleted ${items.size}")
            }
        }
        menu.show(x, y, rows)
    }

    /** Copies pictures (as RefPad keeps them) into a folder the user picked. */
    private fun savePictures(tree: Uri, pics: List<RefBoardItem>) {
        val ctx = root.context.applicationContext
        val list = pics.mapNotNull { it.image?.let { img -> img.fileName to it.source } }
        Storage.io.execute {
            var saved = 0
            try {
                val parent = android.provider.DocumentsContract.buildDocumentUriUsingTree(
                    tree, android.provider.DocumentsContract.getTreeDocumentId(tree))
                for ((n, entry) in list.withIndex()) {
                    val (file, src) = entry
                    val f = java.io.File(Storage.imgDir, file)
                    if (!f.exists()) continue
                    val ext = file.substringAfterLast('.', "jpg")
                    val mime = if (ext.equals("png", true)) "image/png" else "image/jpeg"
                    val stem = src.substringBeforeLast('.').ifEmpty { "${DataManager.boardTitle} ${n + 1}" }
                    val doc = android.provider.DocumentsContract.createDocument(ctx.contentResolver, parent, mime, "$stem.$ext") ?: continue
                    ctx.contentResolver.openOutputStream(doc)?.use { out -> f.inputStream().use { it.copyTo(out) } }
                    saved++
                }
            } catch (e: Exception) {
                android.util.Log.w("RefPad", "Saving pictures failed", e)
            }
            main.post { host.toast(if (saved > 0) "Saved $saved picture${if (saved == 1) "" else "s"}" else "Couldn't save the pictures there") }
        }
    }

    /** Size, turn and where the picture came from; Replace picture keeps its place and looks. */
    private fun showPictureInfo(item: RefBoardItem, x: Float, y: Float) {
        val img = item.image ?: return
        val rows = ArrayList<Row>()
        rows += Header(item.source.ifEmpty { "Picture" })
        val parts = ArrayList<String>()
        parts += "${img.width} × ${img.height} pixels"
        item.crop?.let { parts += "cropped to ${it.width().toInt()} × ${it.height().toInt()}" }
        val turn = item.rotation + item.angle
        if (turn != 0f) parts += "turned ${if (turn % 1f == 0f) turn.toInt() else turn}°"
        rows += Item(parts.joinToString(" · "), R.drawable.ic_info, enabled = false) {}
        rows += Item(if (item.source.isEmpty()) "Pasted, shared, or from a PDF" else "From ${item.source}", R.drawable.ic_image, enabled = false) {}
        if (host.canPickFiles) {
            rows += Item("Replace picture…", R.drawable.ic_image) {
                host.pickReplacement { uri -> Importer.replacePicture(root.context, uri, item) }
            }
            rows += Item("Save to a folder…", R.drawable.ic_export) { host.pickSaveFolder { uri -> savePictures(uri, listOf(item)) } }
        }
        menu.show(x, y, rows)
    }

    private fun openLink(url: String) {
        try {
            root.context.startActivity(android.content.Intent(android.content.Intent.ACTION_VIEW, Uri.parse(url)))
        } catch (e: android.content.ActivityNotFoundException) {
            host.toast("No app can open that link")
        }
    }

    private fun showNoteMenu(item: RefBoardItem, x: Float, y: Float) {
        val colours = MenuCard.Grid(Notes.COLOURS.map { (name, look) ->
            Item(look.label, R.drawable.ic_dot, highlight = item.noteColor == name, tint = look.card) {
                editItem(item) { it.noteColor = name }
            }
        }, columns = 6)
        val links = Notes.links(item.note).take(5).map { url ->
            val short = url.substringAfter("//")
            Item("Open " + if (short.length > 34) short.take(33) + "…" else short, R.drawable.ic_open_full) { openLink(url) }
        }
        menu.show(
            x, y, listOf(
                Header("Note"),
                colours,
                Item("Edit note", R.drawable.ic_note) { editNote(item) },
                Item("Opacity (${Math.round(item.opacity * 100)}%)…", R.drawable.ic_opacity) { chooseOpacity(item, x, y) },
                Item(if (item.locked) "Unlock" else "Lock in place", R.drawable.ic_lock) { editItem(item) { it.locked = !it.locked } },
                Item("Zoom to this note", R.drawable.ic_zoom) { canvas.fitItem(item) }
            ) + links + (if (item.group.isNotEmpty()) listOf(Item("Ungroup", R.drawable.ic_group) { ungroup(item) }) else emptyList()
            ) + (if (toolbarCollapsed) listOf(
                Item("Copy", R.drawable.ic_copy) { copySelected() },
                Item("Delete", R.drawable.ic_delete, danger = true) { deleteItem(item) }
            ) else emptyList())
        )
    }

    // ---------------------------------------------------------------- Drawing, groups, snapping

    /** The Draw button: pick a tool (drawing starts), a colour and a thickness; tap Draw → Stop to finish. */
    private fun showDrawMenu() {
        val drawing = canvas.drawTool != null
        val (x, y) = btnDraw?.let { anchorBelow(it) } ?: (canvas.width / 2f to canvas.height / 2f)
        val rows = ArrayList<Row>()
        rows += Header(if (drawing) "Drawing · one finger draws, two move the board" else "Draw on the board")
        if (drawing) rows += Item("Stop drawing", R.drawable.ic_close, highlight = true) { stopDrawing() }
        rows += MenuCard.Grid(Ink.TOOLS.map { (label, kind) ->
            Item(label, R.drawable.ic_draw, highlight = drawing && inkTool.kind == kind) { startDrawing(inkTool.copy(kind = kind)) }
        }, columns = 5)
        rows += MenuCard.Grid(Ink.COLOURS.map { (label, hex) ->
            val c = android.graphics.Color.parseColor(hex)
            Item(label, R.drawable.ic_dot, highlight = inkTool.color == c, tint = c) { startDrawing(inkTool.copy(color = c)) }
        }, columns = 6)
        rows += MenuCard.Grid(Ink.WIDTHS.map { (label, w) ->
            Item(label, R.drawable.ic_draw, highlight = inkTool.widthDp == w) { startDrawing(inkTool.copy(widthDp = w)) }
        }, columns = 3)
        menu.show(x, y, rows)
    }

    private fun startDrawing(tool: RefCanvasView.InkTool) {
        val was = canvas.drawTool
        inkTool = tool
        if (DataManager.mode != DataManager.MODE_BOARD) DataManager.setMode(DataManager.MODE_BOARD)
        canvas.drawTool = tool
        updateSelectionTools()
        if (was == null || was.kind != tool.kind) {
            val what = Ink.TOOLS.first { it.second == tool.kind }.first
            host.toast("$what: draw with one finger · two fingers move the board · Draw → Stop to finish")
        }
    }

    private fun stopDrawing() {
        canvas.drawTool = null
        updateSelectionTools()
    }

    private fun showInkMenu(item: RefBoardItem, x: Float, y: Float) {
        val ink = item.ink ?: return
        val rows = ArrayList<Row>()
        rows += Header("Drawing")
        rows += MenuCard.Grid(Ink.COLOURS.map { (label, hex) ->
            val c = android.graphics.Color.parseColor(hex)
            Item(label, R.drawable.ic_dot, highlight = ink.color == c, tint = c) {
                editItem(item) { it.ink = it.ink?.withColor(c) }
            }
        }, columns = 6)
        rows += MenuCard.Grid(Ink.WIDTHS.map { (label, w) ->
            val units = w * root.resources.displayMetrics.density / canvas.zoomLevel() / item.scale
            Item(label, R.drawable.ic_draw) { editItem(item) { it.ink = it.ink?.withWidth(units) } }
        }, columns = 3)
        rows += Item("Opacity (${Math.round(item.opacity * 100)}%)…", R.drawable.ic_opacity) { chooseOpacity(item, x, y) }
        rows += Item(if (item.locked) "Unlock" else "Lock in place", R.drawable.ic_lock) { editItem(item) { it.locked = !it.locked } }
        if (item.group.isNotEmpty()) rows += Item("Ungroup", R.drawable.ic_group) { ungroup(item) }
        rows += Item("Copy", R.drawable.ic_copy) { copySelected() }
        rows += Item("Delete", R.drawable.ic_delete, danger = true) { deleteItem(item) }
        menu.show(x, y, rows)
    }

    private fun ungroup(item: RefBoardItem) {
        val g = item.group
        if (g.isEmpty()) return
        for (i in DataManager.items) if (i.group == g) i.group = ""
        canvas.select(canvas.selectedItem)
        DataManager.boardChanged()
        host.toast("Ungrouped")
    }

    private fun toggleSnap() {
        canvas.snap = !canvas.snap
        prefs.edit().putBoolean("snap_grid", canvas.snap).apply()
        host.toast(if (canvas.snap) "Snap to grid on: moved pictures line up on the grid" else "Snap to grid off")
    }

    private fun chooseOpacity(item: RefBoardItem, x: Float, y: Float) {
        val opts = listOf(1f, 0.75f, 0.5f, 0.25f)
        choose(x, y, "Opacity", opts.map { "${Math.round(it * 100)}%" to (abs(it - item.opacity) < 0.01f) }, R.drawable.ic_opacity) { i ->
            editItem(item) { it.opacity = opts[i] }
        }
    }

    private fun showBoardMenu(x: Float, y: Float, pasteAt: Pair<Float, Float>?) {
        val hasItems = DataManager.items.isNotEmpty()
        val hasPictures = DataManager.items.any { !it.isNote }
        val rows = ArrayList<Row>()
        rows += Header(DataManager.boardTitle)
        if (host.hasGallery) rows += Item("All boards", R.drawable.ic_grid) { host.showGallery() }
        rows += Item("New board", R.drawable.ic_add) { newBoard() }
        rows += Item("Duplicate board", R.drawable.ic_copy, enabled = DataManager.hasContent) { duplicateBoard() }
        // Phones hide the board name (which has rename, copy and files): offer those here instead.
        if (tvTitle == null || !tvTitle.isShown) {
            rows += Item("Rename, copy, files…", R.drawable.ic_history) { main.post { menu.show(x, y, boardFileRows()) } }
        }
        rows += Header("Board")
        rows += Item("Select several…", R.drawable.ic_arrange, enabled = hasItems) {
            canvas.selectingBox = true
            host.toast("Drag a box around the pictures")
        }
        rows += Item("Arrange & align…", R.drawable.ic_arrange, enabled = DataManager.items.size >= 2) {
            main.post { showGroupMenu(DataManager.items.toList(), x, y, whole = true) }
        }
        rows += Item(if (canvas.snap) "Snap to grid  ✓" else "Snap to grid", R.drawable.ic_grid, highlight = canvas.snap) { toggleSnap() }
        rows += Item("Draw…", R.drawable.ic_draw) { main.post { showDrawMenu() } }
        rows += Item("Add a note", R.drawable.ic_note) { addNote(pasteAt) }
        rows += Item("Paste", R.drawable.ic_paste, enabled = DataManager.clipboard != null || !compact) {
            paste(pasteAt?.first, pasteAt?.second)
        }
        rows += Item("Practise with these images", R.drawable.ic_timer, enabled = hasPictures) {
            DataManager.practiceWithBoardImages()
            DataManager.setMode(DataManager.MODE_PRACTICE)
        }
        rows += Item("Arrange in rows", R.drawable.ic_arrange, enabled = hasItems) { DataManager.autoArrange() }
        rows += Item("Export board as a picture (PNG)", R.drawable.ic_export, enabled = hasItems) {
            canvas.finishCrop()
            host.createExportFile(DataManager.boardTitle)
        }
        rows += Item("Clear board", R.drawable.ic_delete, danger = true, enabled = hasItems, confirm = "Tap again to clear the board") {
            canvas.finishCrop()
            DataManager.clearBoard()
            showUndo("Board cleared")
        }
        rows += host.extraMenuItems()
        menu.show(x, y, rows)
    }

    private fun showPracticeMenu(x: Float, y: Float) {
        val hasPoses = DataManager.practice.isNotEmpty()
        val pose = DataManager.currentPose()
        val rows = ArrayList<Row>()
        rows += Header("Practice")
        rows += Item("Add this pose to the board", R.drawable.ic_image, enabled = pose != null) { poseToBoard() }
        rows += Item("Open PDF art book", R.drawable.ic_pdf) { host.pickPdf(Importer.Target.PRACTICE) }
        rows += Item("Add images", R.drawable.ic_image) { host.pickImages(Importer.Target.PRACTICE) }
        rows += Item("Use board images", R.drawable.ic_arrange, enabled = DataManager.items.any { !it.isNote }) {
            DataManager.practiceWithBoardImages()
        }
        rows += Item(if (PracticeTimer.plan != null) "Class…  (running)" else "Timed class…", R.drawable.ic_class) {
            main.post { showClassMenuAt(x, y) }
        }
        rows += Item(if (PracticeTimer.memory) "Memory mode  ✓" else "Memory mode", R.drawable.ic_memory) { toggleMemory() }
        rows += Item("Practice history", R.drawable.ic_chart) { host.showHistory() }
        rows += Item("Reset zoom", R.drawable.ic_fit, enabled = hasPoses) { canvas.resetPoseZoom() }
        rows += Item("Clear practice list", R.drawable.ic_delete, danger = true, enabled = hasPoses, confirm = "Tap again to clear practice") {
            DataManager.clearPractice()
        }
        rows += host.extraMenuItems()
        menu.show(x, y, rows)
    }

    /** The picture (or PDF page) on screen in practice goes onto the board as well. */
    private fun poseToBoard() {
        when (val pose = DataManager.currentPose()) {
            is Pose.Image -> {
                DataManager.addToBoard(pose.image)
                host.toast("Added to the board")
            }
            is Pose.PdfPage -> Importer.pageToBoard(root.context, pose.docId, pose.page)
            null -> {}
        }
    }

    // ---------------------------------------------------------------- PDF reader tools

    private fun updatePdfTools() {
        btnSpread.isSelected = viewer.spread
        btnPages.isSelected = viewer.stripShown
        btnSnip.isSelected = viewer.snipping
        btnBookmark.isSelected = viewer.isBookmarked(viewer.currentPage)
        val hasDoc = DataManager.currentDoc != null
        for (v in listOf(btnSpread, btnPages, btnSearch, btnSnip, btnBookmark)) v.isEnabled = hasDoc
    }

    private fun toggleSnip() {
        if (DataManager.currentDoc == null) return host.toast("Open a PDF first")
        val on = !viewer.snipping
        viewer.setSnipping(on)
        if (on) host.toast("Drag a box around the part you want on the board")
    }

    private fun toggleBookmark(page: Int) {
        if (DataManager.currentDoc == null) return host.toast("Open a PDF first")
        val on = viewer.toggleBookmark(page)
        updatePdfTools()
        host.toast(if (on) "Page ${page + 1} bookmarked" else "Bookmark removed")
    }

    // Search: a small bar at the top with the words, the match count, previous / next and close.
    private var searchBar: View? = null
    private var tvSearchQuery: TextView? = null
    private var tvSearchCount: TextView? = null
    private var searchQuery = ""
    private var searchDoc: ViewerDoc? = null
    private var searching = false

    private fun openSearch() {
        val doc = DataManager.currentDoc ?: return host.toast("Open a PDF first")
        if (!PdfSearch.supported) return host.toast("Finding text needs Android 15 or newer")
        host.askText("Find in “${doc.title}”", "Word or phrase", searchQuery) { q ->
            if (q.isNotBlank()) runSearch(doc, q.trim())
        }
    }

    private fun runSearch(doc: ViewerDoc, q: String) {
        searchQuery = q
        searchDoc = doc
        searching = true
        showSearchBar()
        tvSearchQuery?.text = "“$q”"
        viewer.clearHits()
        updateSearchCount()
        var first = true
        PdfSearch.search(doc.docId, q, onHits = { batch ->
            if (searchDoc === doc && DataManager.currentDoc === doc) {
                viewer.addHits(batch)
                if (first) {
                    first = false
                    viewer.showHit(0)
                }
                updateSearchCount()
            }
        }, onDone = { n ->
            if (searchDoc === doc) {
                searching = false
                if (n < 0) {
                    tvSearchCount?.text = "Can't search this PDF"
                } else {
                    updateSearchCount()
                }
            }
        })
    }

    private fun updateSearchCount() {
        val n = viewer.hitCount
        tvSearchCount?.text = when {
            n == 0 && searching -> "Searching…"
            n == 0 -> "Not found"
            else -> "${viewer.hitIndex + 1} of $n" + if (searching) "…" else ""
        }
    }

    private fun showSearchBar() {
        val bar = searchBar ?: buildSearchBar().also { searchBar = it }
        val d = root.resources.displayMetrics.density
        (bar.layoutParams as? FrameLayout.LayoutParams)?.let {
            it.topMargin = viewer.paddingTop + (6 * d).toInt()
            bar.layoutParams = it
        }
        bar.visibility = View.VISIBLE
    }

    private fun closeSearch() {
        if (searchDoc == null && searchBar?.visibility != View.VISIBLE) return
        PdfSearch.cancel()
        searching = false
        searchDoc = null
        viewer.clearHits()
        searchBar?.visibility = View.GONE
    }

    private fun buildSearchBar(): View {
        val ctx = root.context
        val d = ctx.resources.displayMetrics.density
        fun dp(v: Int) = (v * d).toInt()
        val bar = android.widget.LinearLayout(ctx).apply {
            orientation = android.widget.LinearLayout.HORIZONTAL
            gravity = android.view.Gravity.CENTER_VERTICAL
            setBackgroundResource(R.drawable.bg_chip)
            elevation = 8 * d
            setPadding(dp(10), dp(2), dp(4), dp(2))
            isClickable = true
        }
        val tint = android.content.res.ColorStateList.valueOf(ctx.getColor(R.color.text_primary))
        bar.addView(ImageView(ctx).apply {
            setImageResource(R.drawable.ic_search)
            imageTintList = android.content.res.ColorStateList.valueOf(ctx.getColor(R.color.accent))
        }, android.widget.LinearLayout.LayoutParams(dp(18), dp(18)))
        val query = TextView(ctx).apply {
            setTextColor(ctx.getColor(R.color.text_primary))
            textSize = 13f
            maxWidth = dp(if (compact) 90 else 220)
            isSingleLine = true
            ellipsize = android.text.TextUtils.TruncateAt.END
            setPadding(dp(8), dp(8), dp(8), dp(8))
            setOnClickListener { openSearch() }
        }
        bar.addView(query)
        val count = TextView(ctx).apply {
            setTextColor(ctx.getColor(R.color.text_muted))
            textSize = 12f
            setPadding(dp(2), 0, dp(6), 0)
        }
        bar.addView(count)
        fun button(icon: Int, desc: String, action: () -> Unit) = ImageButton(ctx).apply {
            setImageResource(icon)
            imageTintList = tint
            setBackgroundResource(R.drawable.bg_tool)
            contentDescription = desc
            setOnClickListener { action() }
        }
        val size = android.widget.LinearLayout.LayoutParams(dp(38), dp(38))
        bar.addView(button(R.drawable.ic_page_up, "Previous match") { viewer.showHit(viewer.hitIndex - 1); updateSearchCount() }, size)
        bar.addView(button(R.drawable.ic_page_down, "Next match") { viewer.showHit(viewer.hitIndex + 1); updateSearchCount() }, size)
        bar.addView(button(R.drawable.ic_close, "Close search") { closeSearch() }, size)
        tvSearchQuery = query
        tvSearchCount = count
        (menuHostView as FrameLayout).addView(bar, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
            android.view.Gravity.TOP or android.view.Gravity.CENTER_HORIZONTAL
        ))
        return bar
    }

    // ---------------------------------------------------------------- Board files

    private fun updateTitle() {
        val t = tvTitle ?: return
        t.setTextIfChanged(DataManager.boardTitle)
    }

    /** All boards, rename, new, duplicate, and .refpad files (every board saves itself in the library). */
    private fun boardFileRows(): List<Row> {
        val hasItems = DataManager.items.isNotEmpty()
        val rows = ArrayList<Row>()
        rows += Header(DataManager.boardTitle)
        if (host.hasGallery) rows += Item("All boards", R.drawable.ic_grid) { host.showGallery() }
        rows += Item(if (DataManager.boardName.isEmpty()) "Name this board…" else "Rename board…", R.drawable.ic_note) { askBoardName(rename = true) }
        rows += Item("New board", R.drawable.ic_add) { newBoard() }
        rows += Item("Duplicate board", R.drawable.ic_copy, enabled = DataManager.hasContent) { duplicateBoard() }
        rows += Item("Save as a .refpad file…", R.drawable.ic_export, enabled = hasItems) { host.createBoardFile(DataManager.boardTitle) }
        rows += Item("Open a .refpad file…", R.drawable.ic_folder) { host.openBoardFile() }
        return rows
    }

    private fun duplicateBoard() {
        DataManager.saveNow() // the copy gets the newest changes
        val name = "${DataManager.boardTitle} copy"
        BoardLibrary.duplicate(DataManager.boardId, name) { id ->
            if (id == null) host.toast("Couldn't copy this board")
            else DataManager.openFromLibrary(id) { ok -> if (ok) host.toast("Now showing the copy, “$name”") }
        }
    }

    private fun showBoardFileMenu(anchor: View) {
        val (x, y) = anchorBelow(anchor)
        menu.show(x, y, boardFileRows())
    }

    private fun newBoard() = beforeSwitch {
        DataManager.replaceBoard(emptyList(), null, "")
        DataManager.setMode(DataManager.MODE_BOARD)
        askBoardName(rename = false)
    }

    /** Asks for the board's name: for a new board (optional), or to rename / name the current one. */
    private fun askBoardName(rename: Boolean) {
        val current = DataManager.boardName
        host.askText(
            if (!rename) "Name your new board" else if (current.isEmpty()) "Name this board" else "Rename board",
            "e.g. Chapter 3 references", if (rename) current else ""
        ) { text ->
            if (text.isBlank()) return@askText
            BoardFiles.rename(root.context, text)
        }
    }

    /**
     * Opens a board file; called after the user picked one or tapped a recent board.
     * [fromOtherApp]: opened from Files, a chat or a drop, so RefPad may not be allowed to save into it.
     */
    fun openBoard(uri: Uri, fromOtherApp: Boolean = false) {
        val ctx = root.context
        if (fromOtherApp) {
            beforeSwitch { BoardFiles.load(ctx, uri, fromOtherApp = true) }
            return
        }
        if (uri.toString() == DataManager.boardUri) {
            // The board that is showing: bring back the saved version.
            val hasItems = DataManager.items.isNotEmpty()
            if (hasItems && !DataManager.boardDirty) {
                DataManager.setMode(DataManager.MODE_BOARD)
                host.toast("“${DataManager.boardTitle}” is already open")
            } else if (hasItems) {
                val (x, y) = centre()
                menu.show(x, y, listOf(
                    Header("Go back to the saved “${DataManager.boardTitle}”?"),
                    Item("Open the saved version", R.drawable.ic_history, confirm = "Tap again – your newest changes go") {
                        BoardFiles.load(ctx, uri)
                    }
                ))
            } else {
                BoardFiles.load(ctx, uri)
            }
            return
        }
        beforeSwitch { BoardFiles.load(ctx, uri) }
    }

    /** Before another board is shown: the board on screen is kept in the library (and saved to its file, if it has one). */
    private fun beforeSwitch(then: () -> Unit) {
        if (DataManager.boardUri != null && DataManager.boardDirty && DataManager.items.isNotEmpty()) {
            BoardFiles.saveCurrent(root.context, quiet = true)
        }
        then()
    }

    private fun centre(): Pair<Float, Float> {
        val d = root.resources.displayMetrics.density
        return menuHostView.width / 2f - 130f * d to menuHostView.height / 3f
    }

    // ---------------------------------------------------------------- Choosing PDF pages for the board

    private fun showToBoardMenu(anchor: View) {
        val doc = DataManager.currentDoc ?: return host.toast("Open a PDF first")
        val (x, y) = anchorBelow(anchor)
        val page = viewer.currentPage
        menu.show(x, y, listOf(
            Header("Add to the board"),
            Item("This page (${page + 1})", R.drawable.ic_image) { pageToBoard(page) },
            Item("All ${doc.pageCount} pages", R.drawable.ic_arrange) { startChoosing(null) },
            Item("Choose pages…", R.drawable.ic_pdf) { startChoosing(listOf(page)) }
        ))
    }

    /** Starts choosing pages in the reader: all of them ([pages] null) or just [pages]. */
    private fun startChoosing(pages: List<Int>?) {
        if (DataManager.currentDoc == null) return
        setToolbarCollapsed(false) // choosing pages needs its Add / Cancel bar
        viewer.startChoosing(all = pages == null)
        if (pages != null) viewer.choose(pages)
        updateMode()
    }

    private fun stopChoosing() {
        viewer.stopChoosing()
        updateMode()
    }

    private fun updateChooseCount(n: Int) {
        val total = viewer.pageCount
        tvChooseCount.setTextIfChanged(if (compact) "$n/$total" else "$n of $total")
        root.findViewById<View>(R.id.btn_choose_add)?.isEnabled = n > 0
    }

    private fun askPageNumbers() {
        val total = viewer.pageCount
        host.askText("Pages to add", "e.g. 1-5, 8, 12-20", pagesText(viewer.chosenPages())) { text ->
            val pages = parsePages(text, total)
            if (pages == null) host.toast("Type page numbers between 1 and $total, like 1-5, 8, 12-20")
            else viewer.choose(pages)
        }
    }

    private fun addChosenPages() {
        val doc = DataManager.currentDoc ?: return
        val pages = viewer.chosenPages()
        if (pages.isEmpty()) return host.toast("Tap pages to choose them first")
        viewer.stopChoosing()
        updateMode()
        Importer.pagesToBoard(root.context, doc, pages)
    }

    /** Asks where shared files should go (board or practice). */
    fun chooseDestination(what: String, isPdf: Boolean, onChosen: (Importer.Target) -> Unit) {
        val w = menuHostView.width.toFloat()
        val h = menuHostView.height.toFloat()
        val rows = ArrayList<Row>()
        rows += Header("Add $what to")
        if (isPdf) rows += Item("PDF reader", R.drawable.ic_pdf) { onChosen(Importer.Target.VIEWER) }
        rows += Item("Board", R.drawable.ic_image) { onChosen(Importer.Target.BOARD) }
        rows += Item("Practice", R.drawable.ic_timer) { onChosen(Importer.Target.PRACTICE) }
        menu.show(w / 2f - 130f * root.resources.displayMetrics.density, h / 3f, rows)
    }
}

/** Changing a label's text makes Android re-measure the screen; skip it when nothing changed. */
private fun TextView.setTextIfChanged(value: CharSequence) {
    if (!android.text.TextUtils.equals(text, value)) text = value
}

/** "1-5, 8, 12-" -> 0-based page numbers; null if the text can't be understood. */
fun parsePages(text: String, count: Int): List<Int>? {
    val pages = sortedSetOf<Int>()
    for (part in text.split(',', ' ', ';').map { it.trim() }.filter { it.isNotEmpty() }) {
        val m = Regex("""^(\d*)\s*[-–]\s*(\d*)$""").find(part)
        var a: Int
        var b: Int
        if (m != null && (m.groupValues[1].isNotEmpty() || m.groupValues[2].isNotEmpty())) {
            a = m.groupValues[1].toIntOrNull() ?: 1
            b = m.groupValues[2].toIntOrNull() ?: count
            if (a > b) a = b.also { b = a }
        } else {
            a = part.toIntOrNull() ?: return null
            b = a
        }
        if (a < 1 || a > count) return null
        for (p in a..minOf(b, count)) pages.add(p - 1)
    }
    return pages.toList()
}

/** [0,1,2,3,7] -> "1-4, 8" */
fun pagesText(pages: List<Int>): String {
    val out = ArrayList<String>()
    var start = -1
    var prev = -2
    for (p in pages.sorted() + listOf(Int.MIN_VALUE)) {
        if (p == prev + 1) {
            prev = p
            continue
        }
        if (start >= 0) out += if (prev > start) "${start + 1}-${prev + 1}" else "${start + 1}"
        start = p
        prev = p
    }
    return out.joinToString(", ")
}
