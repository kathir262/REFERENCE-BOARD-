package com.refpad.app

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Movie
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import java.io.File

/**
 * Animated GIFs on the board. A GIF keeps its own file (like RefPad for Windows) and android.graphics.Movie
 * plays it. Pause, step and speed belong to the stored file and last while RefPad runs.
 */
@Suppress("DEPRECATION")
object Gifs {
    private const val MAX_FILE = 40L * 1024 * 1024
    const val STEP_MS = 100

    class Player(private val movie: Movie) {
        val duration = movie.duration().coerceAtLeast(1)
        var paused = false
            private set
        var speed = 1f
            private set
        private var anchor = SystemClock.uptimeMillis()
        private var at = 0L
        private var frame: Bitmap? = null

        /** Milliseconds into the animation. */
        fun position(): Long =
            if (paused) at else at + ((SystemClock.uptimeMillis() - anchor) * speed).toLong()

        fun toggle() {
            if (paused) {
                anchor = SystemClock.uptimeMillis()
                paused = false
            } else {
                at = position()
                paused = true
            }
        }

        /** Moves [ms] forward or back and pauses there. */
        fun step(ms: Int) {
            at = ((position() + ms) % duration + duration) % duration
            paused = true
        }

        fun changeSpeed(s: Float) {
            at = position()
            anchor = SystemClock.uptimeMillis()
            speed = s
        }

        /** The picture at the current time (one bitmap, reused). */
        fun frame(): Bitmap? {
            val w = movie.width()
            val h = movie.height()
            if (w <= 0 || h <= 0) return null
            val b = frame ?: Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888).also { frame = it }
            movie.setTime((position() % duration).toInt())
            b.eraseColor(Color.TRANSPARENT)
            movie.draw(Canvas(b), 0f, 0f)
            return b
        }
    }

    private val main = Handler(Looper.getMainLooper())
    private val players = HashMap<String, Player?>()
    private val loading = HashSet<String>()

    fun isGif(name: String) = name.endsWith(".gif", ignoreCase = true)

    /** The player for a stored GIF, or null (not a GIF, still, or loading: [ready] runs once it can play). */
    fun player(name: String, ready: () -> Unit): Player? {
        if (!isGif(name)) return null
        if (players.containsKey(name)) return players[name]
        if (loading.add(name)) {
            Storage.io.execute {
                val p = load(File(Storage.imgDir, name))
                main.post {
                    players[name] = p
                    loading.remove(name)
                    if (p != null) ready()
                }
            }
        }
        return null
    }

    private fun load(file: File): Player? {
        if (file.length() !in 1..MAX_FILE) return null
        val m = try {
            Movie.decodeFile(file.path)
        } catch (e: Throwable) {
            null
        } ?: return null
        return if (m.duration() > 0 && m.width() > 0 && m.height() > 0) Player(m) else null
    }

    /** True if [file] is a GIF with more than one frame (it is then kept as it is). */
    fun isAnimated(file: File): Boolean {
        if (file.length() !in 7..MAX_FILE) return false
        val head = ByteArray(4)
        file.inputStream().use { if (it.read(head) != 4) return false }
        if (String(head, Charsets.US_ASCII) != "GIF8") return false
        return load(file) != null
    }
}
