package com.netvoice.app

import android.app.Activity
import android.os.Bundle
import android.view.Gravity
import android.widget.TextView

class MainActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        setContentView(
            TextView(this).apply {
                text = getString(com.netvoice.app.R.string.app_name)
                textSize = 32f
                gravity = Gravity.CENTER
            },
        )
    }
}
