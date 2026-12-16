package com.refpad.app

import android.graphics.RectF
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

/**
 * Laying pictures out on the board: arrange, make the same size, align and spread evenly (the same tools as
 * RefPad for Windows). Works on the items in place; the caller records the change for undo. Uses each item's
 * box on the board, so turned pictures line up by what you see.
 */
object BoardLayout {
    private const val GAP = 24f

    private fun box(it: RefBoardItem) = RectF().also { r -> it.boundsInto(r) }

    private fun moveBoxTo(it: RefBoardItem, left: Float, top: Float) {
        val b = box(it)
        it.x += left - b.left
        it.y += top - b.top
    }

    /** Tidy rows from where the first item is. how: rows, packed (tallest first), name or random. */
    fun arrange(items: List<RefBoardItem>, aspect: Float, how: String) {
        if (items.isEmpty()) return
        val order = when (how) {
            "packed" -> items.sortedByDescending { box(it).height() }
            "name" -> items.sortedBy { it.source.lowercase().ifEmpty { it.note.lowercase() } }
            "random" -> items.shuffled()
            else -> items
        }
        val boxes = items.map { box(it) }
        val left0 = boxes.minOf { it.left }
        val top0 = boxes.minOf { it.top }
        val area = boxes.sumOf { (it.width() * it.height()).toDouble() }
        val limit = max(boxes.maxOf { it.width() }, (sqrt(max(1.0, area) * max(0.3f, aspect)) * 1.15).toFloat())
        var x = 0f
        var y = 0f
        var rowH = 0f
        for (it in order) {
            val b = box(it)
            if (x > 0 && x + b.width() > limit) {
                x = 0f
                y += rowH + GAP
                rowH = 0f
            }
            moveBoxTo(it, left0 + x, top0 + y)
            x += b.width() + GAP
            rowH = max(rowH, b.height())
        }
    }

    /** Same height, width or size (area) at their average; each keeps its centre. */
    fun sameSize(items: List<RefBoardItem>, how: String) {
        val list = items.filter { !it.isNote && !it.locked }
        if (list.size < 2) return
        val vals = list.map {
            when (how) {
                "height" -> it.effectiveHeight
                "width" -> it.effectiveWidth
                else -> sqrt(it.effectiveWidth * it.effectiveHeight)
            }
        }
        val target = vals.average().toFloat()
        for ((it, v) in list.zip(vals)) if (v > 0f) it.setScaleAroundCenter(it.scale * target / v)
    }

    /** Lines items up by edges (left, right, top, bottom) or puts them in one column / row (hcenter, vcenter). */
    fun align(items: List<RefBoardItem>, how: String) {
        val list = items.filter { !it.locked }
        if (list.size < 2) return
        val boxes = list.map { box(it) }
        when (how) {
            "left" -> { val v = boxes.minOf { it.left }; for ((it, b) in list.zip(boxes)) it.x += v - b.left }
            "right" -> { val v = boxes.maxOf { it.right }; for ((it, b) in list.zip(boxes)) it.x += v - b.right }
            "top" -> { val v = boxes.minOf { it.top }; for ((it, b) in list.zip(boxes)) it.y += v - b.top }
            "bottom" -> { val v = boxes.maxOf { it.bottom }; for ((it, b) in list.zip(boxes)) it.y += v - b.bottom }
            "hcenter" -> { val v = boxes.map { it.centerX() }.average().toFloat(); for ((it, b) in list.zip(boxes)) it.x += v - b.centerX() }
            "vcenter" -> { val v = boxes.map { it.centerY() }.average().toFloat(); for ((it, b) in list.zip(boxes)) it.y += v - b.centerY() }
        }
    }

    /** Equal gaps across ("x") or down ("y"); the first and last stay where they are. */
    fun spread(items: List<RefBoardItem>, axis: String) {
        val list = items.filter { !it.locked }
        if (list.size < 3) return
        val sorted = if (axis == "x") list.sortedBy { box(it).left } else list.sortedBy { box(it).top }
        val boxes = sorted.map { box(it) }
        if (axis == "x") {
            val gap = (boxes.last().right - boxes.first().left - boxes.sumOf { it.width().toDouble() }.toFloat()) / (boxes.size - 1)
            var x = boxes.first().left
            for ((it, b) in sorted.zip(boxes)) { it.x += x - b.left; x += b.width() + gap }
        } else {
            val gap = (boxes.last().bottom - boxes.first().top - boxes.sumOf { it.height().toDouble() }.toFloat()) / (boxes.size - 1)
            var y = boxes.first().top
            for ((it, b) in sorted.zip(boxes)) { it.y += y - b.top; y += b.height() + gap }
        }
    }

    @Suppress("unused")
    private fun clamp(v: Float, lo: Float, hi: Float) = min(max(v, lo), hi)
}
