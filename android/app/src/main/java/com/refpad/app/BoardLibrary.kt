package com.refpad.app

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.os.Handler
import android.os.Looper
import android.util.Log
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.concurrent.ConcurrentHashMap

/**
 * The board library: every board is kept inside RefPad, like the canvases of a drawing app (for example
 * one mood board per manga series), and saves itself. The gallery lists them. Pictures are shared with
 * the rest of the app (Storage.imgDir); a board only stores where they are and how they look.
 *
 * Inside filesDir/board/library:
 *   <id>.json   name, pictures and notes, linked .refpad file (if any), time of the last change
 *   <id>.jpg    small preview for the gallery
 */
object BoardLibrary {
    private const val TAG = "RefPad"
    private const val THUMB_SIDE = 720

    class Entry(
        val id: String,
        val name: String,
        val edited: Long,
        val pictures: Int,
        val notes: Int,
        val uri: String?
    ) {
        val title: String get() = name.ifEmpty { "Untitled board" }
    }

    class Loaded(val id: String, val name: String, val uri: String?, val edited: Long, val items: List<RefBoardItem>, val missing: Int)

    private val main = Handler(Looper.getMainLooper())
    private var dir: File? = null

    /** Board id of each linked .refpad file, so opening that file again shows the same board, not a copy. */
    private val idByUri = ConcurrentHashMap<String, String>()

    fun init(context: Context) {
        dir = File(context.filesDir, "board/library").apply { mkdirs() }
        list { } // fills idByUri
    }

    private fun d(): File = dir ?: throw IllegalStateException("BoardLibrary.init was not called")
    private fun boardFile(id: String) = File(d(), "$id.json")
    fun thumbFile(id: String) = File(d(), "$id.jpg")

    fun idForUri(uri: String): String? = idByUri[uri]

    // ---------------------------------------------------------------- Listing

    /** Every board in the library, the most recently changed first (background thread). */
    private fun scan(): List<Entry> {
        val out = ArrayList<Entry>()
        val files = dir?.listFiles { f -> f.name.endsWith(".json") } ?: return out
        for (f in files) {
            try {
                val j = JSONObject(f.readText())
                val items = j.optJSONArray("items") ?: JSONArray()
                var pictures = 0
                for (i in 0 until items.length()) if (items.optJSONObject(i)?.has("f") == true) pictures++
                val id = f.name.removeSuffix(".json")
                val uri = j.optString("uri").ifEmpty { null }
                uri?.let { idByUri[it] = id }
                out.add(Entry(id, j.optString("name"), j.optLong("edited", f.lastModified()), pictures, items.length() - pictures, uri))
            } catch (e: Exception) {
                Log.w(TAG, "Skipping an unreadable board ${f.name}", e)
            }
        }
        out.sortByDescending { it.edited }
        return out
    }

    /** Lists the boards in the background; [done] gets them on the main thread. */
    fun list(done: (List<Entry>) -> Unit) {
        if (dir == null) return done(emptyList())
        Storage.io.execute {
            val l = try {
                scan()
            } catch (t: Throwable) {
                Log.w(TAG, "Listing boards failed", t)
                emptyList()
            }
            main.post { done(l) }
        }
    }

    /** Picture files used by any board in the library (background thread; the start-up clean-up keeps them). */
    fun imagesUsed(): Set<String> {
        val used = HashSet<String>()
        val files = dir?.listFiles { f -> f.name.endsWith(".json") } ?: return used
        for (f in files) {
            try {
                val items = JSONObject(f.readText()).optJSONArray("items") ?: continue
                for (i in 0 until items.length()) items.optJSONObject(i)?.optString("f")?.takeIf { it.isNotEmpty() }?.let { used.add(it) }
            } catch (e: Exception) {
                Log.w(TAG, "Couldn't read ${f.name}", e)
            }
        }
        return used
    }

    // ---------------------------------------------------------------- Saving

    /** The board as the library stores it (built on the main thread). */
    fun encode(name: String, uri: String?, edited: Long, items: List<RefBoardItem>): String =
        JSONObject()
            .put("v", 1)
            .put("name", name)
            .put("uri", uri ?: "")
            .put("edited", edited)
            .put("items", Storage.encodeItems(items))
            .toString()

    /** Writes a board (in the background, in order with the other saves). */
    fun write(id: String, json: String, uri: String?) {
        uri?.let { idByUri[it] = id }
        Storage.io.execute { writeNow(id, json) }
    }

    private fun writeNow(id: String, json: String) {
        try {
            val tmp = File(d(), "$id.json.tmp")
            tmp.writeText(json)
            val target = boardFile(id)
            if (!tmp.renameTo(target)) {
                target.delete()
                tmp.renameTo(target)
            }
        } catch (e: Exception) {
            Log.w(TAG, "Saving board $id failed", e)
        }
    }

    /** Takes a board out of the library (its pictures go at the next start if no other board uses them). */
    fun remove(id: String) {
        idByUri.entries.removeAll { it.value == id }
        Storage.io.execute {
            boardFile(id).delete()
            thumbFile(id).delete()
        }
    }

    /** Draws the gallery preview of a board from [items] (snapshots taken on the main thread). */
    fun writeThumb(id: String, items: List<RefBoardItem>, background: Int) {
        val bg = when (background) {
            DataManager.BG_GREY -> Color.parseColor("#76767A")
            DataManager.BG_LIGHT -> Color.parseColor("#E8E8EB")
            else -> Color.parseColor("#0E0E10")
        }
        Storage.io.execute {
            if (items.isEmpty()) {
                thumbFile(id).delete()
                return@execute
            }
            try {
                val bmp = BoardExport.render(items, bg, THUMB_SIDE)
                val tmp = File(d(), "$id.jpg.tmp")
                tmp.outputStream().use { bmp.compress(Bitmap.CompressFormat.JPEG, 85, it) }
                bmp.recycle()
                val target = thumbFile(id)
                if (!tmp.renameTo(target)) {
                    target.delete()
                    tmp.renameTo(target)
                }
            } catch (t: Throwable) {
                Log.w(TAG, "Couldn't draw the preview of board $id", t)
            }
        }
    }

    /** The preview of a board, scaled down to about [width] pixels (background thread), or null. */
    fun readThumb(id: String, width: Int): Bitmap? {
        val f = thumbFile(id)
        if (!f.exists()) return null
        return try {
            val o = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeFile(f.path, o)
            var sample = 1
            while (o.outWidth / (sample * 2) >= width) sample *= 2
            BitmapFactory.decodeFile(f.path, BitmapFactory.Options().apply { inSampleSize = sample })
        } catch (t: Throwable) {
            null
        }
    }

    // ---------------------------------------------------------------- Opening, renaming, copying

    /** Reads a board in the background, sharing pictures already in memory; [done] gets it on the main thread (null: unreadable). */
    fun load(id: String, inMemory: Map<String, RefImage>, done: (Loaded?) -> Unit) {
        Storage.io.execute {
            val result = try {
                val j = JSONObject(boardFile(id).readText())
                val cache = HashMap<String, RefImage?>()
                var missing = 0
                val items = Storage.decodeItems(j.optJSONArray("items") ?: JSONArray()) { name ->
                    val img = inMemory[name] ?: if (cache.containsKey(name)) cache[name] else {
                        val f = File(Storage.imgDir, name)
                        val loaded = ImageLoader.loadSaved(f)?.let { RefImage(name, it, ImageLoader.loadSavedPreview(f)) }
                        cache[name] = loaded
                        loaded
                    }
                    if (img == null) missing++
                    img
                }
                Loaded(id, j.optString("name"), j.optString("uri").ifEmpty { null }, j.optLong("edited", 0L), items, missing)
            } catch (t: Throwable) {
                Log.w(TAG, "Opening board $id failed", t)
                null
            }
            main.post { done(result) }
        }
    }

    /** Renames a board that is not on screen (the one on screen is renamed through DataManager). */
    fun rename(id: String, name: String, done: () -> Unit) {
        Storage.io.execute {
            try {
                val j = JSONObject(boardFile(id).readText()).put("name", name)
                writeNow(id, j.toString())
            } catch (e: Exception) {
                Log.w(TAG, "Renaming board $id failed", e)
            }
            main.post(done)
        }
    }

    /** Copies board [id] as a new board called [name] (not linked to any file); [done] gets the new id, or null. */
    fun duplicate(id: String, name: String, done: (String?) -> Unit) {
        Storage.io.execute {
            val newId = try {
                val j = JSONObject(boardFile(id).readText())
                    .put("name", name)
                    .put("uri", "")
                    .put("edited", System.currentTimeMillis())
                val copy = Storage.newId()
                writeNow(copy, j.toString())
                thumbFile(id).takeIf { it.exists() }?.copyTo(thumbFile(copy), overwrite = true)
                copy
            } catch (e: Exception) {
                Log.w(TAG, "Copying board $id failed", e)
                null
            }
            main.post { done(newId) }
        }
    }
}
