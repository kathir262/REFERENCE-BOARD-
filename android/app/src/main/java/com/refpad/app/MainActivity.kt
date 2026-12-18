package com.refpad.app

import android.app.Activity
import android.content.ClipboardManager
import android.content.Intent
import android.content.res.Configuration
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.util.Log
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import android.window.OnBackInvokedCallback
import android.window.OnBackInvokedDispatcher

class MainActivity : Activity(), BoardController.Host {

    companion object {
        private const val REQ_OVERLAY = 1
        private const val REQ_IMAGES = 2
        private const val REQ_PDF = 3
        private const val REQ_FOLDER = 4
        private const val REQ_OPEN_BOARD = 5
        private const val REQ_CREATE_BOARD = 6
        private const val REQ_EXPORT = 8
        private const val REQ_SAVE_FOLDER = 9
        private const val REQ_REPLACE = 10
    }

    private lateinit var controller: BoardController
    private lateinit var gallery: BoardGallery
    /** Updates Back handling when the mode changes (Back from the board opens the gallery). */
    private val modeListener = object : DataManager.Listener {
        override fun onModeChanged() = updateBackHandling()
    }
    private var pendingTarget = Importer.Target.BOARD

    /** Phone-sized screen: the top bar gets a slimmer layout. */
    private val isPhone get() = resources.configuration.smallestScreenWidthDp < 600

    /**
     * A phone's top bar has room for the three mode buttons and two icons only:
     * the wordmark and the + button go (adding is in the bottom toolbar and the menus),
     * and the practice timer moves to its own pill just under the bar.
     */
    /**
     * A phone held upright gives the top bar about 310dp: Board, Practice and PDF at their full width
     * would push the ⋮ button off the end. Upright they share what the icons leave (equal widths, the
     * text shrinks a little if it must); sideways they keep their own width. Runs again when the phone turns.
     */
    private fun fitTopBar() {
        if (!isPhone) return
        val d = resources.displayMetrics.density
        fun dp(v: Float) = (v * d).toInt()
        val upright = resources.configuration.screenWidthDp < 600
        val bar = findViewById<LinearLayout>(R.id.top_bar) ?: return
        bar.setPaddingRelative(dp(if (upright) 12f else 18f), 0, dp(if (upright) 4f else 8f), 0)
        val segs = findViewById<View>(R.id.seg_board).parent as LinearLayout
        val spacer = bar.getChildAt(bar.indexOfChild(segs) + 1)
        segs.layoutParams = LinearLayout.LayoutParams(
            if (upright) 0 else ViewGroup.LayoutParams.WRAP_CONTENT, dp(42f), if (upright) 1f else 0f
        ).apply {
            marginStart = if (upright) dp(2f) else resources.getDimensionPixelSize(R.dimen.seg_margin_start)
            marginEnd = if (upright) dp(4f) else 0
        }
        spacer?.visibility = if (upright) View.GONE else View.VISIBLE
        val gap = resources.getDimensionPixelSize(R.dimen.seg_gap)
        val pad = if (upright) dp(4f) else resources.getDimensionPixelSize(R.dimen.seg_padding)
        for ((i, id) in listOf(R.id.seg_board, R.id.seg_practice, R.id.seg_pdf).withIndex()) {
            val t = findViewById<TextView>(id)
            t.layoutParams = LinearLayout.LayoutParams(
                if (upright) 0 else ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.MATCH_PARENT, if (upright) 1f else 0f
            ).apply { if (i > 0) marginStart = if (upright) dp(4f) else gap }
            t.minWidth = 0
            t.minimumWidth = 0
            t.setPaddingRelative(pad, 0, pad, 0)
            // Text only shrinks to fit with maxLines (singleLine stops it); sideways it is singleLine again.
            t.isSingleLine = !upright
            if (upright) {
                t.maxLines = 1
                t.ellipsize = null
            }
            if (Build.VERSION.SDK_INT >= 26) {
                if (upright) {
                    fun sp(v: Float) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP, v, resources.displayMetrics).toInt()
                    t.setAutoSizeTextTypeUniformWithConfiguration(sp(10f), sp(13.5f), 1, TypedValue.COMPLEX_UNIT_PX)
                } else {
                    t.setAutoSizeTextTypeWithDefaults(TextView.AUTO_SIZE_TEXT_TYPE_NONE)
                    t.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13.5f)
                }
            }
        }
        bar.requestLayout()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        fitTopBar()
    }

    private fun adaptForPhone(root: FrameLayout) {
        findViewById<View>(R.id.tv_app_title).visibility = View.GONE
        findViewById<View>(R.id.btn_add).visibility = View.GONE
        val hud = findViewById<View>(R.id.hud_card)
        (hud.parent as ViewGroup).removeView(hud)
        val d = resources.displayMetrics.density
        hud.background = getDrawable(R.drawable.bg_hud)
        hud.setPadding((16 * d).toInt(), (6 * d).toInt(), (16 * d).toInt(), (8 * d).toInt())
        hud.elevation = 7 * d
        root.addView(hud, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
            Gravity.TOP or Gravity.CENTER_HORIZONTAL
        ))
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        DataManager.init(this)

        savedInstanceState?.getString("target")?.let { pendingTarget = Importer.Target.valueOf(it) }
        val root = findViewById<FrameLayout>(R.id.main_root)
        if (isPhone) adaptForPhone(root)
        fitTopBar()
        controller = BoardController(root, root, compact = false, host = this)
        gallery = BoardGallery(root, controller, this) { startFloating() }
        gallery.onShowingChanged = { updateBackHandling() }
        findViewById<View>(R.id.btn_float).setOnClickListener { startFloating() }
        findViewById<View>(R.id.btn_gallery)?.setOnClickListener { gallery.show() }
        setupEdgeToEdge(root)
        controller.menu.onShowingChanged = { updateBackHandling() }
        // Like a drawing app: RefPad opens on the gallery of boards (not when it was opened to import something).
        val incoming = intent?.action in setOf(Intent.ACTION_SEND, Intent.ACTION_SEND_MULTIPLE, Intent.ACTION_VIEW)
        if (savedInstanceState == null && !incoming && Modes.isOn(this, DataManager.MODE_BOARD)) {
            DataManager.whenRestored { if (!isFinishing) gallery.show(askName = false) } // after the board is back, so it is listed
        }
        // The board and the PDF reader paint the whole screen themselves; skipping the window
        // background saves one full-screen fill on every frame.
        root.post { window.setBackgroundDrawable(null) }

        // Don't import a share twice when Android recreates the screen.
        if (savedInstanceState == null) root.post { if (!AppUpdater.handleInstallStatus(this, intent)) handleShare(intent) }
        setupDrop(root)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        if (AppUpdater.handleInstallStatus(this, intent)) return
        handleShare(intent)
    }

    override fun onStart() {
        super.onStart()
        controller.reloadToolbarSide() // Settings may have moved it
        controller.attach()
        DataManager.addListener(modeListener)
        val boardOn = Modes.isOn(this, DataManager.MODE_BOARD)
        findViewById<View>(R.id.btn_gallery)?.visibility = if (boardOn) View.VISIBLE else View.GONE
        if (!boardOn && gallery.isShowing) gallery.hide()
        else if (gallery.isShowing) gallery.rebuild() // Settings may have turned Practice or PDF off
        updateBackHandling()
        PracticeTimer.hostShown()
        // Website version only: a newer RefPad on GitHub is offered at most once a day.
        window.decorView.postDelayed({ if (!isFinishing) AppUpdater.checkOnStart(this) }, 4000)
    }

    override fun onStop() {
        controller.detach()
        DataManager.removeListener(modeListener)
        PracticeTimer.hostHidden()
        BoardFiles.saveIfNeeded(this)
        DataManager.saveNow()
        DataManager.saveThumbnail() // the gallery shows the board as you left it
        super.onStop()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString("target", pendingTarget.name)
    }

    // ---------------------------------------------------------------- Back gesture

    private var backCallback: OnBackInvokedCallback? = null

    /** What Back does right now: close a menu, go to the gallery, or nothing (leave RefPad). */
    private fun backAction(): (() -> Unit)? = when {
        controller.menu.isShowing -> { { controller.menu.dismiss() } }
        // The gallery is the home screen: Back from any mode goes there, and Back there leaves RefPad.
        !gallery.isShowing && Modes.isOn(this, DataManager.MODE_BOARD) -> { { gallery.show() } }
        else -> null
    }

    /** Android 13+: Back is only taken over while it has something to do inside RefPad. */
    private fun updateBackHandling() {
        if (Build.VERSION.SDK_INT < 33 || !::gallery.isInitialized) return
        val wanted = backAction() != null
        if (wanted && backCallback == null) {
            val cb = OnBackInvokedCallback { backAction()?.invoke() }
            onBackInvokedDispatcher.registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT, cb)
            backCallback = cb
        } else if (!wanted && backCallback != null) {
            backCallback?.let { onBackInvokedDispatcher.unregisterOnBackInvokedCallback(it) }
            backCallback = null
        }
    }

    @Deprecated("Used on Android 12 and older only; newer versions use the callback above")
    override fun onBackPressed() {
        val action = backAction()
        if (action != null) action() else super.onBackPressed()
    }

    // ---------------------------------------------------------------- Edge to edge

    /**
     * Android 15+ always draws apps behind the status and navigation bars.
     * The board fills the whole screen; the bars and buttons are pushed clear of the system bars.
     */
    private fun setupEdgeToEdge(root: View) {
        if (Build.VERSION.SDK_INT >= 30) {
            window.setDecorFitsSystemWindows(false)
        } else {
            @Suppress("DEPRECATION")
            root.systemUiVisibility = View.SYSTEM_UI_FLAG_LAYOUT_STABLE or
                View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
        }
        if (Build.VERSION.SDK_INT < 35) {
            @Suppress("DEPRECATION")
            window.statusBarColor = Color.TRANSPARENT
            @Suppress("DEPRECATION")
            window.navigationBarColor = Color.TRANSPARENT
        }
        val d = resources.displayMetrics.density
        fun dp(v: Int) = (v * d).toInt()
        val topBar = findViewById<View>(R.id.top_bar)
        val toolbar = findViewById<View>(R.id.toolbar)
        val chip = findViewById<View>(R.id.status_chip)
        val canvas = findViewById<View>(R.id.ref_canvas)
        val viewer = findViewById<View>(R.id.pdf_viewer)
        val scrim = findViewById<View>(R.id.status_scrim)
        val bubble = findViewById<View>(R.id.toolbar_bubble)

        root.setOnApplyWindowInsetsListener { _, insets ->
            val (l, t, r, b) = if (Build.VERSION.SDK_INT >= 30) {
                val i = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout())
                listOf(i.left, i.top, i.right, i.bottom)
            } else {
                @Suppress("DEPRECATION")
                listOf(insets.systemWindowInsetLeft, insets.systemWindowInsetTop, insets.systemWindowInsetRight, insets.systemWindowInsetBottom)
            }
            val barSide = if (isPhone && resources.configuration.screenWidthDp < 600) dp(8) else dp(12) // upright phone: every dp counts
            (topBar.layoutParams as FrameLayout.LayoutParams).apply {
                topMargin = dp(10) + t; leftMargin = barSide + l; rightMargin = barSide + r
            }
            val side = controller.toolbarSide
            (toolbar.layoutParams as FrameLayout.LayoutParams).apply {
                if (side == BoardController.SIDE_BOTTOM) {
                    topMargin = 0; bottomMargin = dp(16) + b; leftMargin = dp(12) + l; rightMargin = dp(12) + r
                } else {
                    // Standing on a side: between the top bar and the bottom of the screen.
                    topMargin = dp(84) + t; bottomMargin = dp(16) + b
                    leftMargin = dp(12) + l; rightMargin = dp(12) + r
                }
            }
            bottomInset = b
            (chip.layoutParams as FrameLayout.LayoutParams).bottomMargin = dp(if (controller.toolbarCollapsed) 88 else 104) + b
            scrim.layoutParams.height = t
            scrim.requestLayout()
            // On phones the timer pill sits under the bar, so poses are fitted below it.
            val hudSpace = if (isPhone) dp(56) else 0
            if (isPhone) {
                val hud = findViewById<View>(R.id.hud_card)
                (hud.layoutParams as FrameLayout.LayoutParams).topMargin = dp(78) + t
                hud.requestLayout()
            }
            // Room for the toolbar where it is; minimised to a circle, pictures and pages use the whole space.
            val collapsed = controller.toolbarCollapsed
            val bottom = if (collapsed || side != BoardController.SIDE_BOTTOM) dp(16) else dp(100)
            val padL = if (!collapsed && side == BoardController.SIDE_LEFT) dp(104) else 0
            val padR = if (!collapsed && side == BoardController.SIDE_RIGHT) dp(104) else 0
            canvas.setPadding(l + padL, dp(80) + t + hudSpace, r + padR, bottom + b)
            viewer.setPadding(l + padL, dp(80) + t, r + padR, bottom + b)
            (bubble.layoutParams as FrameLayout.LayoutParams).apply {
                bottomMargin = dp(18) + b; leftMargin = dp(18) + l
            }
            bubble.requestLayout()
            topBar.requestLayout()
            toolbar.requestLayout()
            chip.requestLayout()
            insets
        }
        root.requestApplyInsets()
    }

    // ---------------------------------------------------------------- BoardController.Host

    override fun pickImages(target: Importer.Target) {
        pendingTarget = target
        Pickers.launch(this, Pickers.images(), Pickers.imagesFallback(), REQ_IMAGES)
    }

    override fun pickPdf(target: Importer.Target) {
        pendingTarget = target
        Pickers.launch(this, Pickers.pdf(), Pickers.pdfFallback(), REQ_PDF)
    }

    override val canPickFolder = true

    private var onSaveFolder: ((Uri) -> Unit)? = null
    private var onReplacement: ((Uri) -> Unit)? = null

    override fun pickSaveFolder(onPicked: (Uri) -> Unit) {
        onSaveFolder = onPicked
        if (!Pickers.launch(this, Pickers.folder(), null, REQ_SAVE_FOLDER)) onSaveFolder = null
    }

    override fun pickReplacement(onPicked: (Uri) -> Unit) {
        onReplacement = onPicked
        val single = Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("image/*")
        if (!Pickers.launch(this, single, null, REQ_REPLACE)) onReplacement = null
    }

    override fun pickFolder(target: Importer.Target) {
        pendingTarget = target
        Pickers.launch(this, Pickers.folder(), null, REQ_FOLDER)
    }

    override fun pasteFromSystem(): Boolean {
        val clip = try {
            getSystemService(ClipboardManager::class.java)?.primaryClip
        } catch (e: Exception) {
            null
        } ?: return false
        val uris = (0 until clip.itemCount).mapNotNull { clip.getItemAt(it).uri }
        if (uris.isEmpty()) return false
        Importer.importImages(this, uris, Importer.Target.BOARD)
        return true
    }

    /** The last row of every ⋮ menu: Settings (highlighted when an update is waiting). */
    override fun extraMenuItems(): List<MenuCard.Item> {
        val update = AppUpdater.availableVersion(this)
        return listOf(
            MenuCard.Item(if (update != null) "Settings  ·  update $update" else "Settings", R.drawable.ic_settings, highlight = update != null) {
                startActivity(Intent(this, SettingsActivity::class.java))
            }
        )
    }

    override fun toast(text: String) = Toast.makeText(this, text, Toast.LENGTH_SHORT).show()

    override fun openSettings() = startActivity(Intent(this, SettingsActivity::class.java))

    override fun openBoardFile() {
        Pickers.launch(this, Pickers.openBoard(), null, REQ_OPEN_BOARD)
    }

    override fun createBoardFile(suggestedName: String) {
        if (!Pickers.launch(this, Pickers.createBoard(suggestedName), null, REQ_CREATE_BOARD)) BoardFiles.afterSaveAs = null
    }

    override fun askText(title: String, hint: String, initial: String, multiLine: Boolean, onClosed: (() -> Unit)?, onOk: (String) -> Unit) =
        Pickers.askText(this, overlay = false, title = title, hint = hint, initial = initial, multiLine = multiLine, onClosed = onClosed, onOk = onOk)

    override fun createExportFile(suggestedName: String) {
        Pickers.launch(this, Pickers.createPng(suggestedName), null, REQ_EXPORT)
    }

    override fun showHistory() = HistoryDialog.show(this, overlay = false)

    override val canFloat = true
    override val hasGallery: Boolean get() = Modes.isOn(this, DataManager.MODE_BOARD)
    override val canPickFiles = true
    override fun showGallery() = gallery.show()

    override fun toolbarCollapsedChanged(collapsed: Boolean) {
        findViewById<View>(R.id.main_root).requestApplyInsets()
        findViewById<View>(R.id.status_chip).let {
            (it.layoutParams as FrameLayout.LayoutParams).bottomMargin =
                (if (collapsed) 88 else 104).let { v -> (v * resources.displayMetrics.density).toInt() } + bottomInset
            it.requestLayout()
        }
    }

    private var bottomInset = 0

    override fun floatItem(item: RefBoardItem) {
        DataManager.floatFocusId = item.id
        startFloating()
    }

    // ---------------------------------------------------------------- Results

    @Deprecated("Plain Activity result API; this app uses no AndroidX libraries")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == REQ_OVERLAY) {
            if (canDrawOverlays()) startFloatingService()
            else toast("Allow \"Appear on top\" to use the floating window")
            return
        }
        if (requestCode == REQ_CREATE_BOARD && resultCode != RESULT_OK) BoardFiles.afterSaveAs = null
        if (resultCode != RESULT_OK) return
        when (requestCode) {
            REQ_SAVE_FOLDER -> data?.data?.let { uri -> onSaveFolder?.invoke(uri) }.also { onSaveFolder = null }
            REQ_REPLACE -> data?.data?.let { uri -> onReplacement?.invoke(uri) }.also { onReplacement = null }
            REQ_OPEN_BOARD -> data?.data?.let {
                gallery.hide() // the opened file becomes a board in the gallery and shows now
                controller.openBoard(it)
            }
            REQ_CREATE_BOARD -> data?.data?.let { BoardFiles.created(this, it) }
            REQ_EXPORT -> data?.data?.let { BoardExport.export(this, it) }
            REQ_IMAGES -> Importer.importImages(this, Importer.urisFrom(data), pendingTarget)
            REQ_PDF -> Importer.importPdfs(this, Importer.urisFrom(data), pendingTarget)
            REQ_FOLDER -> data?.data?.let { Importer.importFolder(this, it, pendingTarget) }
        }
    }

    /** Images or a PDF shared from another app (Gallery, browser, Files…), or a board file opened from Files. */
    private fun handleShare(intent: Intent?) {
        if (intent == null) return
        if (intent.action == Intent.ACTION_VIEW) {
            intent.data?.let { controller.openBoard(it, fromOtherApp = true) }
            return
        }
        val uris: List<Uri> = when (intent.action) {
            Intent.ACTION_SEND -> listOfNotNull(streamExtra(intent))
            Intent.ACTION_SEND_MULTIPLE -> streamListExtra(intent)
            else -> return
        }
        if (uris.isEmpty()) return
        // A .refpad board shared from a chat or cloud app.
        val type = intent.type ?: ""
        if (!type.startsWith("image/") && type != "application/pdf") {
            controller.openBoard(uris[0], fromOtherApp = true)
            return
        }
        val isPdf = intent.type == "application/pdf"
        controller.chooseDestination(if (isPdf) "this PDF" else if (uris.size == 1) "this image" else "${uris.size} images", isPdf) { target ->
            if (isPdf) Importer.importPdfs(this, uris, target) else Importer.importImages(this, uris, target)
        }
    }

    @Suppress("DEPRECATION")
    private fun streamExtra(intent: Intent): Uri? =
        if (Build.VERSION.SDK_INT >= 33) intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
        else intent.getParcelableExtra(Intent.EXTRA_STREAM)

    @Suppress("DEPRECATION")
    private fun streamListExtra(intent: Intent): List<Uri> =
        (if (Build.VERSION.SDK_INT >= 33) intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri::class.java)
        else intent.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM)) ?: emptyList()

    // ---------------------------------------------------------------- Drag and drop

    /**
     * Pictures, PDFs and boards dragged in from another app (split screen, a tablet's taskbar, Samsung DeX…).
     * Pictures go to the board (or practice, when that is showing); a PDF opens in the reader, or its
     * page chooser on the board.
     */
    private fun setupDrop(root: View) {
        root.setOnDragListener { _, event ->
            when (event.action) {
                android.view.DragEvent.ACTION_DRAG_STARTED -> {
                    val d = event.clipDescription
                    event.localState != DragOut.LOCAL && d != null && (d.hasMimeType("image/*") || d.hasMimeType("application/pdf") ||
                        d.hasMimeType("application/octet-stream") || d.hasMimeType("application/zip"))
                }
                android.view.DragEvent.ACTION_DRAG_ENTERED -> {
                    if (DataManager.status == null) {
                        DataManager.setStatus("Drop to add")
                        dropHint = true
                    }
                    true
                }
                android.view.DragEvent.ACTION_DRAG_EXITED, android.view.DragEvent.ACTION_DRAG_ENDED -> {
                    if (dropHint) {
                        dropHint = false
                        DataManager.setStatus(null)
                    }
                    true
                }
                android.view.DragEvent.ACTION_DROP -> {
                    if (dropHint) {
                        dropHint = false
                        DataManager.setStatus(null)
                    }
                    dropped(event)
                    true
                }
                else -> true
            }
        }
    }

    private var dropHint = false

    private fun dropped(event: android.view.DragEvent) {
        val clip = event.clipData ?: return
        val uris = (0 until clip.itemCount).mapNotNull { clip.getItemAt(it).uri }
        if (uris.isEmpty()) return
        // Lets RefPad read files from the other app; released once they are open.
        val perms = try {
            requestDragAndDropPermissions(event)
        } catch (e: Exception) {
            null
        }
        val release = { try { perms?.release() } catch (_: Exception) {} }
        val images = ArrayList<Uri>()
        val pdfs = ArrayList<Uri>()
        var board: Uri? = null
        for (u in uris) {
            val type = try { contentResolver.getType(u) } catch (_: Exception) { null } ?: ""
            when {
                type.startsWith("image/") -> images.add(u)
                type == "application/pdf" -> pdfs.add(u)
                board == null -> board = u
            }
        }
        val mode = DataManager.mode
        if (images.isNotEmpty()) {
            Importer.importImages(this, images, if (mode == DataManager.MODE_PRACTICE) Importer.Target.PRACTICE else Importer.Target.BOARD) {
                if (pdfs.isEmpty()) release()
            }
        }
        if (pdfs.isNotEmpty()) {
            val target = when (mode) {
                DataManager.MODE_PRACTICE -> Importer.Target.PRACTICE
                DataManager.MODE_BOARD -> Importer.Target.BOARD
                else -> Importer.Target.VIEWER
            }
            Importer.importPdfs(this, pdfs, target) { release() }
        }
        board?.let { if (images.isEmpty() && pdfs.isEmpty()) controller.openBoard(it, fromOtherApp = true) }
        if (images.isEmpty() && pdfs.isEmpty() && board == null) release()
    }

    // ---------------------------------------------------------------- Floating window

    private fun canDrawOverlays() = Build.VERSION.SDK_INT < 23 || Settings.canDrawOverlays(this)

    private fun startFloating() {
        if (!canDrawOverlays()) {
            toast("Allow \"Appear on top\" for RefPad, then come back")
            try {
                startActivityForResult(
                    Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")),
                    REQ_OVERLAY
                )
            } catch (e: Exception) {
                toast("Open Settings › Apps › RefPad › Appear on top")
            }
            return
        }
        startFloatingService()
    }

    private fun startFloatingService() {
        val intent = Intent(this, FloatingOverlayService::class.java)
        try {
            if (Build.VERSION.SDK_INT >= 26) startForegroundService(intent) else startService(intent)
            DataManager.saveNow()
            finish() // get out of the way of the drawing app
        } catch (e: Exception) {
            Log.e("RefPad", "Could not start floating window", e)
            toast("Could not start the floating window")
        }
    }
}
