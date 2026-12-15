package com.refpad.app

import android.content.Context

/**
 * Which of Board, Practice and PDF show on the top bar (Settings). Any of them can be turned off,
 * but one always stays on.
 */
object Modes {
    private const val PREFS = "refpad"
    private val keys = mapOf(
        DataManager.MODE_BOARD to "mode_board_on",
        DataManager.MODE_PRACTICE to "mode_practice_on",
        DataManager.MODE_PDF to "mode_pdf_on"
    )
    val all = listOf(DataManager.MODE_BOARD, DataManager.MODE_PRACTICE, DataManager.MODE_PDF)

    fun isOn(context: Context, mode: Int): Boolean {
        val key = keys[mode] ?: return true
        return context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean(key, true)
    }

    /** The first mode that is on (Board if somehow none is). */
    fun first(context: Context): Int = all.firstOrNull { isOn(context, it) } ?: DataManager.MODE_BOARD

    /** Turns a mode on or off. Returns false (and changes nothing) when it is the last one on. */
    fun set(context: Context, mode: Int, on: Boolean): Boolean {
        if (!on && all.count { it != mode && isOn(context, it) } == 0) return false
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putBoolean(keys[mode] ?: return false, on).apply()
        return true
    }
}
