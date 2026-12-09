package com.netvoice.app.ui

import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Typeface
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView

/** Dark, high-contrast walkie-talkie palette (contrast ≥ 4.5:1 for body text on BG/SURFACE). */
object Palette {
    const val BG = 0xFF0D1117.toInt()
    const val SURFACE = 0xFF161B22.toInt()
    const val SURFACE_ALT = 0xFF1F2630.toInt()
    const val BORDER = 0xFF30363D.toInt()
    const val TEXT = 0xFFF0F3F6.toInt()
    const val MUTED = 0xFFA3AEBB.toInt()
    const val GREEN = 0xFF2FBF71.toInt()
    const val AMBER = 0xFFF2A93B.toInt()
    const val RED = 0xFFE5484D.toInt()
    const val BLUE = 0xFF58A6FF.toInt()
    const val RIPPLE = 0x33FFFFFF
}

fun Context.dp(value: Int): Int =
    TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, value.toFloat(), resources.displayMetrics).toInt()

fun Context.rounded(color: Int, radiusDp: Int, stroke: Int? = null): GradientDrawable =
    GradientDrawable().apply {
        setColor(color)
        cornerRadius = dp(radiusDp).toFloat()
        if (stroke != null) setStroke(dp(1), stroke)
    }

fun Context.pressable(background: Drawable): Drawable =
    RippleDrawable(ColorStateList.valueOf(Palette.RIPPLE), background, null)

fun Context.label(text: String = "", sizeSp: Float = 16f, color: Int = Palette.TEXT, bold: Boolean = false): TextView =
    TextView(this).apply {
        this.text = text
        setTextColor(color)
        setTextSize(TypedValue.COMPLEX_UNIT_SP, sizeSp)
        if (bold) typeface = Typeface.DEFAULT_BOLD
    }

fun Context.actionButton(text: String, color: Int = Palette.BLUE, filled: Boolean = true, onClick: () -> Unit): Button =
    Button(this).apply {
        this.text = text
        isAllCaps = false
        setTextSize(TypedValue.COMPLEX_UNIT_SP, 16f)
        typeface = Typeface.DEFAULT_BOLD
        setTextColor(if (filled) Palette.BG else color)
        background = pressable(rounded(if (filled) color else Palette.SURFACE, 12, if (filled) null else color))
        minHeight = dp(52)
        minimumHeight = dp(52)
        stateListAnimator = null
        setOnClickListener { onClick() }
    }

fun Context.card(): LinearLayout = LinearLayout(this).apply {
    orientation = LinearLayout.VERTICAL
    background = rounded(Palette.SURFACE, 14, Palette.BORDER)
    setPadding(dp(16), dp(14), dp(16), dp(14))
}

fun Context.vertical(): LinearLayout = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }

fun Context.horizontal(): LinearLayout = LinearLayout(this).apply {
    orientation = LinearLayout.HORIZONTAL
    gravity = Gravity.CENTER_VERTICAL
}

fun View.margins(top: Int = 0, bottom: Int = 0): View {
    val params = (layoutParams as? LinearLayout.LayoutParams)
        ?: LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
    params.topMargin = context.dp(top)
    params.bottomMargin = context.dp(bottom)
    layoutParams = params
    return this
}
