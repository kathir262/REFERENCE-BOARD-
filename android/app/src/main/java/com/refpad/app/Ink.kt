package com.refpad.app

import android.graphics.Color
import android.graphics.Path
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

/**
 * A drawing on the board (a pen line or a shape) instead of a picture or a note. [pts] are x, y pairs around
 * the item's centre at scale 1, in board units; [width] is the line thickness at scale 1.
 * The .refpad format is the same as RefPad for Windows: "ink": {kind, pts [[x, y], ...], color "#RRGGBB", width}.
 */
class Ink(val kind: String, val pts: FloatArray, val color: Int, val width: Float) {
    companion object {
        val KINDS = listOf("pen", "line", "arrow", "rect", "ellipse")
        val TOOLS = listOf("Pen" to "pen", "Line" to "line", "Arrow" to "arrow", "Box" to "rect", "Ellipse" to "ellipse")
        val COLOURS = listOf(
            "Yellow" to "#FACC15", "Red" to "#EF4444", "Blue" to "#3B82F6",
            "Green" to "#22C55E", "White" to "#F4F4F5", "Black" to "#111111"
        )
        /** Line thickness on screen, in dp, at the zoom it is drawn at. */
        val WIDTHS = listOf("Thin" to 2.5f, "Medium" to 5f, "Thick" to 10f)
        private const val MAX_POINTS = 4000

        /** A drawing item from points on the board ([x0, y0, x1, y1, ...]); [width] in board units. */
        fun item(kind: String, board: FloatArray, color: Int, width: Float): RefBoardItem {
            var x0 = Float.MAX_VALUE
            var y0 = Float.MAX_VALUE
            var x1 = -Float.MAX_VALUE
            var y1 = -Float.MAX_VALUE
            for (i in 0 until board.size / 2) {
                x0 = min(x0, board[2 * i]); x1 = max(x1, board[2 * i])
                y0 = min(y0, board[2 * i + 1]); y1 = max(y1, board[2 * i + 1])
            }
            val pad = width / 2f + if (kind == "arrow") width * 2f else 0f
            x0 -= pad; y0 -= pad; x1 += pad; y1 += pad
            val cx = (x0 + x1) / 2f
            val cy = (y0 + y1) / 2f
            val local = FloatArray(min(board.size, MAX_POINTS * 2)) { i -> board[i] - if (i % 2 == 0) cx else cy }
            val item = RefBoardItem(null, scale = 1f, noteW = max(1f, x1 - x0), noteH = max(1f, y1 - y0))
            item.ink = Ink(kind, local, color, width)
            item.x = cx - item.width / 2f
            item.y = cy - item.height / 2f
            return item
        }

        fun fromJson(j: JSONObject?): Ink? {
            if (j == null) return null
            val kind = j.optString("kind")
            if (kind !in KINDS) return null
            val a = j.optJSONArray("pts") ?: return null
            val n = min(a.length(), MAX_POINTS)
            if (n == 0) return null
            val pts = FloatArray(n * 2)
            for (i in 0 until n) {
                val p = a.optJSONArray(i) ?: return null
                pts[2 * i] = p.optDouble(0, 0.0).toFloat()
                pts[2 * i + 1] = p.optDouble(1, 0.0).toFloat()
            }
            val color = try {
                Color.parseColor(j.optString("color", "#FACC15"))
            } catch (e: IllegalArgumentException) {
                Color.parseColor("#FACC15")
            }
            return Ink(kind, pts, color, j.optDouble("width", 6.0).toFloat().coerceIn(0.5f, 80f))
        }

        fun hex(color: Int) = "#%06X".format(color and 0xFFFFFF)
    }

    fun toJson(): JSONObject {
        val a = JSONArray()
        for (i in 0 until pts.size / 2) {
            a.put(JSONArray().put(Math.round(pts[2 * i] * 100) / 100.0).put(Math.round(pts[2 * i + 1] * 100) / 100.0))
        }
        return JSONObject().put("kind", kind).put("pts", a).put("color", hex(color)).put("width", width.toDouble())
    }

    fun withColor(c: Int) = Ink(kind, pts, c, width)
    fun withWidth(w: Float) = Ink(kind, pts, color, w)

    /** The outline, in board units, for an item centred at (cx, cy) shown [k] times its size. */
    fun pathInto(path: Path, cx: Float, cy: Float, k: Float) {
        path.reset()
        val n = pts.size / 2
        if (n == 0) return
        fun px(i: Int) = cx + pts[2 * i] * k
        fun py(i: Int) = cy + pts[2 * i + 1] * k
        if ((kind == "rect" || kind == "ellipse") && n >= 2) {
            val l = min(px(0), px(n - 1)); val r = max(px(0), px(n - 1))
            val t = min(py(0), py(n - 1)); val b = max(py(0), py(n - 1))
            if (kind == "rect") path.addRect(l, t, r, b, Path.Direction.CW) else path.addOval(l, t, r, b, Path.Direction.CW)
            return
        }
        path.moveTo(px(0), py(0))
        for (i in 1 until n) path.lineTo(px(i), py(i))
        if (n == 1) path.lineTo(px(0) + 0.01f, py(0))
        if (kind == "arrow" && n >= 2) {
            val ax = px(0); val ay = py(0); val bx = px(n - 1); val by = py(n - 1)
            val ang = atan2((by - ay).toDouble(), (bx - ax).toDouble())
            val size = max(width * k * 2.5f, hypot(bx - ax, by - ay) * 0.18f)
            for (d in doubleArrayOf(2.6, -2.6)) {
                path.moveTo(bx, by)
                path.lineTo(bx - size * cos(ang - d).toFloat(), by - size * sin(ang - d).toFloat())
            }
        }
    }
}
