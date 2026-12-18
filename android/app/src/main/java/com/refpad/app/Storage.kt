package com.refpad.app

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.os.Process
import android.util.Log
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors

/**
 * Saves the board to the app's private storage and restores it on the next launch.
 *
 * Layout inside filesDir/board:
 *   state.json   positions, sizes and practice list
 *   img/         one compact copy of each imported image (max 1600 px)
 *   pdf/         PDFs used in practice mode (pages are rendered on demand)
 */
object Storage {
    private const val TAG = "RefPad"

    class State(
        val items: List<RefBoardItem>,
        val practice: List<Pose>,
        val practiceIndex: Int,
        val docs: List<ViewerDoc>,
        val mode: Int,
        val boardUri: String?,
        val boardName: String,
        val boardDirty: Boolean,
        /** The board's id in the board library ("" in files saved before the library existed). */
        val boardId: String = "",
        val boardEdited: Long = 0L,
        /** Saved by 1.7.2 or later, where the practice list and PDFs belong to the board on screen. */
        val perBoard: Boolean = false
    )

    private val main = Handler(Looper.getMainLooper())

    /**
     * One low-priority worker thread for all disk and decode work.
     * Imports run one at a time so they never fight the UI or each other for the CPU.
     */
    val io: ExecutorService = Executors.newSingleThreadExecutor { r ->
        Thread({
            Process.setThreadPriority(Process.THREAD_PRIORITY_BACKGROUND)
            r.run()
        }, "refpad-io")
    }

    private lateinit var root: File
    private lateinit var tmpDir: File
    lateinit var imgDir: File
        private set
    lateinit var pdfDir: File
        private set
    private lateinit var stateFile: File

    fun init(context: Context) {
        root = File(context.filesDir, "board")
        imgDir = File(root, "img").apply { mkdirs() }
        pdfDir = File(root, "pdf").apply { mkdirs() }
        tmpDir = File(context.cacheDir, "import")
        stateFile = File(root, "state.json")
    }

    fun newId(): String = UUID.randomUUID().toString().replace("-", "").substring(0, 20)

    fun pdfFile(docId: String) = File(pdfDir, "$docId.pdf")

    fun tempFile(): File {
        tmpDir.mkdirs()
        return File(tmpDir, newId())
    }

    // ---------------------------------------------------------------- Save

    /** Deletes a stored PDF that is no longer needed (only ever called for a copy nothing points at). */
    fun deletePdfLater(docId: String) {
        io.execute { pdfFile(docId).delete() }
    }

    fun encode(
        items: List<RefBoardItem>, practice: List<Pose>, practiceIndex: Int, docs: List<ViewerDoc>, mode: Int,
        boardUri: String?, boardName: String, boardDirty: Boolean, boardId: String, boardEdited: Long
    ): String {
        return JSONObject()
            .put("v", 3)   // 3: the practice list and PDFs belong to the board (1.7.2)
            .put("items", encodeItems(items))
            .put("practice", encodePractice(practice))
            .put("pi", practiceIndex)
            .put("docs", encodeDocs(docs))
            .put("m", mode)
            .put("bu", boardUri ?: "")
            .put("bn", boardName)
            .put("bd", boardDirty)
            .put("bid", boardId)
            .put("be", boardEdited)
            .toString()
    }

    /** Practice poses, as stored in state.json and in the board library. */
    fun encodePractice(practice: List<Pose>): JSONArray {
        val a = JSONArray()
        for (p in practice) {
            when (p) {
                is Pose.Image -> a.put(JSONObject().put("t", "i").put("f", p.image.fileName))
                is Pose.PdfPage -> a.put(JSONObject().put("t", "p").put("d", p.docId).put("p", p.page))
            }
        }
        return a
    }

    /** PDFs and their reading places, as stored in state.json and in the board library. */
    fun encodeDocs(docs: List<ViewerDoc>): JSONArray {
        val a = JSONArray()
        for (d in docs) {
            val aspects = JSONArray()
            for (x in d.aspectList()) aspects.put((x * 10000).toInt() / 10000.0)
            val j = JSONObject()
                .put("d", d.docId)
                .put("t", d.title)
                .put("a", aspects)
                .put("p", d.position.toDouble())
            if (d.spread) j.put("sp", true)
            if (d.bookmarks.isNotEmpty()) j.put("bm", JSONArray().apply { for (b in d.bookmarks) put(b) })
            a.put(j)
        }
        return a
    }

    /** Poses from [a]; [image] finds a stored picture, [pdfOk] says whether a stored PDF is still there. */
    fun decodePractice(a: JSONArray, image: (String) -> RefImage?, pdfOk: (String) -> Boolean): List<Pose> {
        val poses = ArrayList<Pose>()
        for (i in 0 until a.length()) {
            val j = a.optJSONObject(i) ?: continue
            when (j.optString("t")) {
                "i" -> image(j.optString("f"))?.let { poses.add(Pose.Image(it)) }
                "p" -> {
                    val doc = j.optString("d")
                    if (pdfOk(doc)) poses.add(Pose.PdfPage(doc, j.optInt("p")))
                }
            }
        }
        return poses
    }

    fun decodeDocs(a: JSONArray, pdfOk: (String) -> Boolean): List<ViewerDoc> {
        val docs = ArrayList<ViewerDoc>()
        for (i in 0 until a.length()) {
            val j = a.optJSONObject(i) ?: continue
            val id = j.optString("d")
            if (!pdfOk(id)) continue
            val asp = j.optJSONArray("a") ?: continue
            val aspects = FloatArray(asp.length()) { asp.optDouble(it, 1.414).toFloat() }
            if (aspects.isEmpty()) continue
            val marks = java.util.TreeSet<Int>()
            j.optJSONArray("bm")?.let { b -> for (k in 0 until b.length()) b.optInt(k, -1).takeIf { it in aspects.indices }?.let { marks.add(it) } }
            docs.add(ViewerDoc(id, j.optString("t", "PDF"), aspects, j.optDouble("p", 0.0).toFloat(), j.optBoolean("sp", false), marks))
        }
        return docs
    }

    /** The board's pictures and notes, as stored in state.json and in the board library. */
    fun encodeItems(items: List<RefBoardItem>): JSONArray {
        val itemsJson = JSONArray()
        for (it in items) {
            val j = JSONObject()
                .put("x", it.x.toDouble())
                .put("y", it.y.toDouble())
                .put("s", it.scale.toDouble())
                .put("r", it.rotation)
                .put("fl", it.flipped)
                .put("g", it.grayscale)
            val img = it.image
            if (img != null) j.put("f", img.fileName)
            else j.put("n", it.note).put("nw", it.noteW.toDouble()).put("nh", it.noteH.toDouble())
            it.crop?.let { c -> j.put("c", JSONArray().put(c.left.toDouble()).put(c.top.toDouble()).put(c.right.toDouble()).put(c.bottom.toDouble())) }
            if (it.opacity < 1f) j.put("o", it.opacity.toDouble())
            if (it.locked) j.put("lk", true)
            if (it.grid > 0) j.put("gd", it.grid)
            if (it.values > 0) j.put("vs", it.values)
            if (it.blur) j.put("bl", true)
            if (it.angle != 0f) j.put("an", it.angle.toDouble())
            if (it.source.isNotEmpty()) j.put("src", it.source)
            it.ink?.let { ink -> j.put("ink", ink.toJson()) }
            if (it.group.isNotEmpty()) j.put("gp", it.group)
            if (it.noteColor.isNotEmpty()) j.put("nc", it.noteColor)
            itemsJson.put(j)
        }
        return itemsJson
    }

    fun saveAsync(json: String) {
        io.execute {
            try {
                root.mkdirs()
                val tmp = File(root, "state.json.tmp")
                tmp.writeText(json)
                if (!tmp.renameTo(stateFile)) {
                    stateFile.delete()
                    tmp.renameTo(stateFile)
                }
            } catch (e: Exception) {
                Log.w(TAG, "Saving board failed", e)
            }
        }
    }

    // ---------------------------------------------------------------- Load

    fun loadAsync(done: (State?) -> Unit) {
        main.post { DataManager.setStatus("Restoring your board…") }
        io.execute {
            val state = try {
                load()
            } catch (t: Throwable) {
                Log.w(TAG, "Restoring board failed", t)
                null
            }
            main.post {
                DataManager.setStatus(null)
                done(state)
            }
        }
    }

    private fun load(): State? {
        tmpDir.deleteRecursively()
        if (!stateFile.exists()) {
            deleteUnused(BoardLibrary.imagesUsed(), BoardLibrary.pdfsUsed())
            return null
        }
        val json = JSONObject(stateFile.readText())
        val images = HashMap<String, RefImage?>()
        fun image(name: String): RefImage? {
            if (images.containsKey(name)) return images[name]
            val file = File(imgDir, name)
            val bmp = ImageLoader.loadSaved(file)
            val img = bmp?.let { RefImage(name, it, ImageLoader.loadSavedPreview(file)) }
            images[name] = img
            return img
        }

        val items = decodeItems(json.optJSONArray("items") ?: JSONArray(), ::image)

        val pdfExists = HashMap<String, Boolean>()
        val pdfOk = { id: String -> pdfExists.getOrPut(id) { pdfFile(id).exists() } }
        val poses = decodePractice(json.optJSONArray("practice") ?: JSONArray(), ::image, pdfOk)
        val docs = decodeDocs(json.optJSONArray("docs") ?: JSONArray(), pdfOk)

        // Pictures and PDFs of the other boards in the library stay too.
        deleteUnused(images.keys + BoardLibrary.imagesUsed(), pdfExists.filterValues { it }.keys + BoardLibrary.pdfsUsed())
        return State(
            items, poses, json.optInt("pi", 0), docs, json.optInt("m", DataManager.MODE_BOARD),
            json.optString("bu").ifEmpty { null }, json.optString("bn", ""), json.optBoolean("bd", false),
            json.optString("bid", ""), json.optLong("be", 0L), json.optInt("v", 1) >= 3
        )
    }

    /** Pictures and notes from [a]; [image] finds a stored picture by file name (null: it is gone, skip it). */
    fun decodeItems(a: JSONArray, image: (String) -> RefImage?): List<RefBoardItem> {
        val items = ArrayList<RefBoardItem>()
        for (i in 0 until a.length()) {
            val j = a.optJSONObject(i) ?: continue
            val isNote = !j.has("f") && j.has("n")
            val img = if (isNote) null else image(j.optString("f")) ?: continue
            items.add(RefBoardItem(
                image = img,
                x = j.optDouble("x", 0.0).toFloat(),
                y = j.optDouble("y", 0.0).toFloat(),
                scale = j.optDouble("s", img?.let { RefBoardItem.defaultScaleFor(it).toDouble() } ?: 1.0).toFloat()
                    .coerceIn(RefBoardItem.MIN_SCALE, RefBoardItem.MAX_SCALE),
                rotation = if (isNote) 0 else ((j.optInt("r", 0) % 360 + 360) % 360 / 90) * 90,
                flipped = !isNote && j.optBoolean("fl", false),
                grayscale = j.optBoolean("g", false),
                crop = if (img == null) null else readCrop(j.optJSONArray("c"), img),
                opacity = j.optDouble("o", 1.0).toFloat().coerceIn(0.1f, 1f),
                locked = j.optBoolean("lk", false),
                grid = j.optInt("gd", 0).coerceIn(0, 12),
                values = j.optInt("vs", 0).takeIf { it in 2..5 } ?: 0,
                blur = j.optBoolean("bl", false),
                note = if (isNote) j.optString("n") else "",
                noteW = j.optDouble("nw", RefBoardItem.NOTE_WIDTH.toDouble()).toFloat().coerceAtLeast(if (j.has("ink")) 1f else 40f),
                noteH = j.optDouble("nh", 100.0).toFloat().coerceAtLeast(if (j.has("ink")) 1f else 20f)
            ).also { item ->
                if (!isNote) item.angle = j.optDouble("an", 0.0).toFloat()
                item.source = j.optString("src", "")
                if (isNote) item.ink = Ink.fromJson(j.optJSONObject("ink"))
                item.group = j.optString("gp", "")
                item.noteColor = j.optString("nc", "").takeIf { it in Notes.COLOURS } ?: ""
            })
        }
        return items
    }

    /** A saved crop [left, top, right, bottom] in picture pixels, or null if missing or not usable. */
    private fun readCrop(a: JSONArray?, img: RefImage): android.graphics.RectF? {
        if (a == null || a.length() != 4) return null
        val r = android.graphics.RectF(
            a.optDouble(0).toFloat(), a.optDouble(1).toFloat(), a.optDouble(2).toFloat(), a.optDouble(3).toFloat()
        )
        r.intersect(0f, 0f, img.width.toFloat(), img.height.toFloat())
        return r.takeIf { it.width() >= 1f && it.height() >= 1f }
    }

    /** Removes saved files the board no longer uses (only done at startup, before any new import). */
    private fun deleteUnused(keepImages: Set<String>, keepPdfs: Set<String>) {
        imgDir.listFiles()?.forEach { if (it.name !in keepImages) it.delete() }
        pdfDir.listFiles()?.forEach { if (it.name.removeSuffix(".pdf") !in keepPdfs) it.delete() }
    }
}
