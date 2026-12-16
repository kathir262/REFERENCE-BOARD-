package com.refpad.app

import android.content.ClipData
import android.content.ClipDescription
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.ColorMatrix
import android.graphics.ColorMatrixColorFilter
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Point
import android.graphics.Rect
import android.util.Log
import android.view.View
import java.io.File
import java.io.FileOutputStream
import kotlin.math.max
import kotlin.math.roundToInt

/**
 * Drag a picture out of RefPad into another app (split screen): the picture as it looks on the board
 * (cropped, turned, flipped, black and white) goes as a file other apps can read through [PictureProvider].
 */
object DragOut {
    /** Marks RefPad's own drags, so RefPad doesn't take them back in. */
    const val LOCAL = "refpad-drag-out"
    private const val TAG = "DragOut"

    fun start(view: View, item: RefBoardItem): Boolean {
        val ctx = view.context
        val img = item.image ?: return false
        val file = try {
            export(ctx, item, img)
        } catch (e: Exception) {
            Log.w(TAG, "Could not prepare the picture", e)
            null
        } ?: return false
        val uri = PictureProvider.uriFor(ctx, file)
        val mime = PictureProvider.mimeOf(file.name)
        val clip = ClipData(ClipDescription(file.name, arrayOf(mime)), ClipData.Item(uri))
        val thumb = BitmapFactory.decodeFile(file.path, BitmapFactory.Options().apply { inSampleSize = 4 })
        val shadow = if (thumb != null) Shadow(thumb, (110 * ctx.resources.displayMetrics.density).roundToInt())
                     else View.DragShadowBuilder(view)
        return view.startDragAndDrop(clip, shadow, LOCAL, View.DRAG_FLAG_GLOBAL or View.DRAG_FLAG_GLOBAL_URI_READ)
    }

    private fun export(ctx: android.content.Context, item: RefBoardItem, img: RefImage): File? {
        val dir = PictureProvider.folder(ctx)
        dir.mkdirs()
        dir.listFiles()?.forEach { it.delete() }   // only RefPad's earlier drags live here
        val stored = File(Storage.imgDir, img.fileName)
        val stem = item.source.substringBeforeLast('.').filter { it !in "<>:\"/\\|?*" }.trim().ifEmpty { "RefPad picture" }
        val plain = item.crop == null && item.rotation == 0 && !item.flipped && item.angle == 0f &&
            !item.grayscale && item.values == 0 && !item.blur
        if (plain && stored.isFile) {   // nothing changed: the stored file as it is (a GIF stays animated)
            val out = File(dir, "$stem.${img.fileName.substringAfterLast('.')}")
            stored.copyTo(out, overwrite = true)
            return out
        }
        var bmp = BitmapFactory.decodeFile(stored.path) ?: return null
        item.crop?.let { c ->
            val k = bmp.width / img.width.toFloat()
            val r = Rect((c.left * k).roundToInt(), (c.top * k).roundToInt(),
                (c.right * k).roundToInt().coerceAtMost(bmp.width), (c.bottom * k).roundToInt().coerceAtMost(bmp.height))
            if (r.width() > 0 && r.height() > 0) bmp = Bitmap.createBitmap(bmp, r.left, r.top, r.width(), r.height())
        }
        val m = Matrix()
        if (item.flipped) m.postScale(-1f, 1f)
        val turn = item.rotation + item.angle
        if (turn != 0f) m.postRotate(turn)
        if (!m.isIdentity) bmp = Bitmap.createBitmap(bmp, 0, 0, bmp.width, bmp.height, m, true)
        if (item.grayscale || item.values > 0) {
            val g = Bitmap.createBitmap(bmp.width, bmp.height, Bitmap.Config.ARGB_8888)
            Canvas(g).drawBitmap(bmp, 0f, 0f, Paint().apply {
                colorFilter = ColorMatrixColorFilter(ColorMatrix().apply { setSaturation(0f) })
            })
            bmp = g
        }
        val alpha = bmp.hasAlpha() || item.angle != 0f   // a free turn leaves see-through corners
        val out = File(dir, "$stem.${if (alpha) "png" else "jpg"}")
        FileOutputStream(out).use { bmp.compress(if (alpha) Bitmap.CompressFormat.PNG else Bitmap.CompressFormat.JPEG, 95, it) }
        return out
    }

    private class Shadow(private val bmp: Bitmap, side: Int) : View.DragShadowBuilder() {
        private val w: Int
        private val h: Int

        init {
            val s = side / max(bmp.width, bmp.height).coerceAtLeast(1).toFloat()
            w = (bmp.width * s).roundToInt().coerceAtLeast(1)
            h = (bmp.height * s).roundToInt().coerceAtLeast(1)
        }

        override fun onProvideShadowMetrics(outShadowSize: Point, outShadowTouchPoint: Point) {
            outShadowSize.set(w, h)
            outShadowTouchPoint.set(w / 2, h / 2)
        }

        override fun onDrawShadow(canvas: Canvas) {
            canvas.drawBitmap(bmp, null, Rect(0, 0, w, h), Paint(Paint.FILTER_BITMAP_FLAG))
        }
    }
}
