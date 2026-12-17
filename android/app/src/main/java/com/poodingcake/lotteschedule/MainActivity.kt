package com.poodingcake.lotteschedule

import android.app.Activity
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.text.InputType
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter

class MainActivity : Activity() {

    private val prefs by lazy { getSharedPreferences("settings", MODE_PRIVATE) }
    private lateinit var logView: TextView
    private lateinit var scroll: ScrollView
    private lateinit var runBtn: Button
    private lateinit var status: TextView
    private lateinit var tokenBox: LinearLayout
    private val timeFmt = DateTimeFormatter.ofPattern("HH:mm:ss")

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val pad = dp(16)

        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad)
        }

        root.addView(TextView(this).apply {
            text = "롯데 라이브TV 편성표"
            textSize = 22f
            setTypeface(typeface, Typeface.BOLD)
        })
        status = TextView(this).apply {
            textSize = 14f
            setTextColor(Color.DKGRAY)
            setPadding(0, dp(4), 0, dp(12))
        }
        root.addView(status)

        // GitHub 토큰 입력 (처음 한 번)
        tokenBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val tokenInput = EditText(this).apply {
            hint = "GitHub 토큰 붙여넣기 (github_pat_...)"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            setSingleLine()
        }
        tokenBox.addView(tokenInput)
        tokenBox.addView(Button(this).apply {
            text = "토큰 저장"
            setOnClickListener {
                val t = tokenInput.text.toString().trim()
                if (t.length < 20) {
                    appendLog("토큰이 너무 짧습니다. 다시 확인해 주세요.")
                } else {
                    prefs.edit().putString("token", t).apply()
                    tokenInput.setText("")
                    appendLog("토큰을 저장했습니다.")
                    refresh()
                }
            }
        })
        root.addView(tokenBox)

        runBtn = Button(this).apply {
            text = "편성표 업데이트"
            textSize = 20f
            setPadding(0, dp(18), 0, dp(18))
            setOnClickListener { startUpdate() }
        }
        root.addView(runBtn, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { topMargin = dp(8); bottomMargin = dp(8) })

        logView = TextView(this).apply {
            textSize = 13f
            typeface = Typeface.MONOSPACE
            setTextIsSelectable(true)
        }
        scroll = ScrollView(this).apply { addView(logView) }
        root.addView(scroll, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f
        ))

        root.addView(Button(this).apply {
            text = "토큰 다시 입력"
            textSize = 12f
            setOnClickListener {
                prefs.edit().remove("token").apply()
                appendLog("저장된 토큰을 지웠습니다.")
                refresh()
            }
        })

        setContentView(root)
        refresh()
    }

    private fun refresh() {
        val hasToken = !prefs.getString("token", null).isNullOrEmpty()
        tokenBox.visibility = if (hasToken) View.GONE else View.VISIBLE
        runBtn.isEnabled = hasToken
        val last = prefs.getString("last", null)
        status.text = when {
            !hasToken -> "처음 한 번 GitHub 토큰을 입력해 주세요."
            last != null -> "마지막 업데이트: $last"
            else -> "버튼을 누르면 9일치 편성을 받아 GitHub에 올립니다."
        }
    }

    private fun startUpdate() {
        val token = prefs.getString("token", null) ?: return
        runBtn.isEnabled = false
        runBtn.text = "업데이트 중..."
        logView.text = ""
        Thread {
            try {
                val r = Updater.run(token) { appendLog(it) }
                val stamp = LocalDateTime.now().format(DateTimeFormatter.ofPattern("M/d HH:mm"))
                val summary = "$stamp · ${r.rows}건 · ${r.days.size}일" + if (r.uploaded) "" else " (변경 없음)"
                prefs.edit().putString("last", summary).apply()
            } catch (e: Exception) {
                appendLog("오류: ${e.message}")
            } finally {
                runOnUiThread {
                    runBtn.text = "편성표 업데이트"
                    refresh()
                }
            }
        }.start()
    }

    private fun appendLog(msg: String) {
        val line = "[${LocalDateTime.now().format(timeFmt)}] $msg\n"
        runOnUiThread {
            logView.append(line)
            scroll.post { scroll.fullScroll(View.FOCUS_DOWN) }
        }
    }

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
}
