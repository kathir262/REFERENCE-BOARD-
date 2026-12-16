package com.refpad.app

import android.graphics.Color
import android.graphics.Typeface
import android.text.SpannableStringBuilder
import android.text.Spanned
import android.text.TextPaint
import android.text.style.CharacterStyle
import android.text.style.ForegroundColorSpan
import android.text.style.StrikethroughSpan
import android.text.style.StyleSpan

/**
 * Rich notes, kept as plain text so they read the same in RefPad for Windows:
 * **bold**, "[ ] to do" / "[x] done" checklist lines (also "- [ ]"; tap the box to tick it), links
 * (tap one on a selected note, or open it from the note's menu), and a card colour per note.
 */
object Notes {
    private val CHECK = Regex("^(\\s*(?:[-*]\\s+)?)\\[( |x|X)\\]\\s?")
    private val URL = Regex("https?://[^\\s<>\"']+[^\\s<>\"'.,;:!?)\\]]")
    private val BOLD = Regex("\\*\\*(.+?)\\*\\*")

    /** Card, text, side bar and link colours, and the name shown in menus. */
    class Look(card: String, text: String, bar: String, link: String, val label: String) {
        val card = Color.parseColor(card)
        val text = Color.parseColor(text)
        val bar = Color.parseColor(bar)
        val link = Color.parseColor(link)
    }

    /** The same colours as RefPad for Windows ("ncolor" in board files; "" = the usual dark card). */
    val COLOURS = linkedMapOf(
        "" to Look("#2A2A31", "#F4F4F5", "#FACC15", "#7DB7FF", "Dark"),
        "yellow" to Look("#FEF08A", "#1C1917", "#CA8A04", "#1D4ED8", "Yellow"),
        "red" to Look("#FECACA", "#1C1917", "#DC2626", "#1D4ED8", "Red"),
        "blue" to Look("#BFDBFE", "#0F172A", "#2563EB", "#1D4ED8", "Blue"),
        "green" to Look("#BBF7D0", "#052E16", "#16A34A", "#1D4ED8", "Green"),
        "purple" to Look("#E9D5FF", "#1E1B4B", "#9333EA", "#1D4ED8", "Purple")
    )

    fun look(name: String): Look = COLOURS[name] ?: COLOURS.getValue("")

    /** A link in a note: its colour and underline, and the address to open. */
    class LinkSpan(val url: String, private val color: Int) : CharacterStyle() {
        override fun updateDrawState(tp: TextPaint) {
            tp.color = color
            tp.isUnderlineText = true
        }
    }

    /** null for an ordinary line, else whether its box is ticked. */
    fun checked(line: String): Boolean? = CHECK.find(line)?.let { it.groupValues[2] != " " }

    fun links(text: String): List<String> = URL.findAll(text).map { it.value }.toList()

    /** Ticks or unticks the box on line [lineNo] (unchanged if that line has no box). */
    fun toggle(text: String, lineNo: Int): String {
        val lines = text.split("\n").toMutableList()
        if (lineNo !in lines.indices) return text
        val m = CHECK.find(lines[lineNo]) ?: return text
        val i = m.groups[2]!!.range.first
        val l = lines[lineNo]
        lines[lineNo] = l.substring(0, i) + (if (m.groupValues[2] != " ") " " else "x") + l.substring(i + 1)
        return lines.joinToString("\n")
    }

    /** Adds or removes the checklist box at the start of a line. */
    fun toggleBox(line: String): String {
        val m = CHECK.find(line) ?: return "[ ] $line"
        return line.substring(m.range.last + 1)
    }

    /** The note as shown: one paragraph per line, with bold, boxes, links and struck-through ticked lines. */
    fun spanned(text: String, colour: String): Spanned {
        val look = look(colour)
        val faded = Color.argb(140, Color.red(look.text), Color.green(look.text), Color.blue(look.text))
        val out = SpannableStringBuilder()
        text.split("\n").forEachIndexed { n, line ->
            if (n > 0) out.append("\n")
            val start = out.length
            val m = CHECK.find(line)
            val body = if (m != null) {
                out.append(if (m.groupValues[2] != " ") "☒" else "☐").append(" ")
                line.substring(m.range.last + 1)
            } else line
            inline(out, body, look.link)
            if (m != null && m.groupValues[2] != " " && out.length > start) {
                out.setSpan(StrikethroughSpan(), start, out.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                out.setSpan(ForegroundColorSpan(faded), start, out.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            }
        }
        if (out.isEmpty()) out.append(" ")
        return out
    }

    private fun inline(out: SpannableStringBuilder, text: String, link: Int) {
        var last = 0
        for (u in URL.findAll(text)) {
            bold(out, text.substring(last, u.range.first))
            val s = out.length
            out.append(u.value)
            out.setSpan(LinkSpan(u.value, link), s, out.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            last = u.range.last + 1
        }
        bold(out, text.substring(last))
    }

    private fun bold(out: SpannableStringBuilder, text: String) {
        var last = 0
        for (b in BOLD.findAll(text)) {
            out.append(text, last, b.range.first)
            val s = out.length
            out.append(b.groupValues[1])
            out.setSpan(StyleSpan(Typeface.BOLD), s, out.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            last = b.range.last + 1
        }
        out.append(text, last, text.length)
    }
}
