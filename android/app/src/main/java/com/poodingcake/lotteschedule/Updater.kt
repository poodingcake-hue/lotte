package com.poodingcake.lotteschedule

import com.google.gson.GsonBuilder
import com.google.gson.JsonArray
import com.google.gson.JsonElement
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URL
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Base64

/**
 * scripts/update_schedule.py 를 그대로 옮긴 것.
 * 수집 규칙·data.json 병합 방식·JSON 형식이 파이썬 버전과 같아야 한다.
 */
object Updater {
    const val OWNER = "poodingcake-hue"
    const val REPO = "lotte"
    const val DATA_PATH = "frontend/public/data.json"
    const val BRANCH = "main"
    const val COLLECT_DAYS = 9

    private const val LIVE_URL = "https://www.lotteimall.com/main/scheduleLive.lotte?bdDate="
    private val LOTTE_HEADERS = mapOf(
        "User-Agent" to "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 " +
            "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
        "Referer" to "https://www.lotteimall.com/main/viewMain.lotte",
        "Accept" to "application/json, text/plain, */*",
    )
    private val BASIC = DateTimeFormatter.BASIC_ISO_DATE // yyyyMMdd
    private val TIME_RE = Regex("\\d{2}:\\d{2}")

    data class Row(val code: String, val date: String, val name: String)

    class Result(val rows: Int, val days: List<String>, val uploaded: Boolean)

    // ---------------------------------------------------------------- 수집

    fun todayKst(): LocalDate = LocalDate.now(ZoneId.of("Asia/Seoul"))

    fun scrape(log: (String) -> Unit): List<Row> {
        val today = todayKst()
        log("오늘($today) 기준 ${COLLECT_DAYS}일치 수집 시작 (02:00~04:59 제외)")
        val rows = mutableListOf<Row>()
        for (i in 0 until COLLECT_DAYS) {
            val day = today.plusDays(i.toLong())
            val dateVal = day.toString() // yyyy-MM-dd
            if (i > 0) Thread.sleep(1000) // 서버 부담 줄이기
            val programs = try {
                fetchLive(day.format(BASIC), log)
            } catch (e: Exception) {
                log("[${i + 1}/$COLLECT_DAYS] $dateVal 오류: ${e.message}")
                continue
            }
            var n = 0; var prev = 0; var early = 0
            for (pe in programs) {
                val p = pe.asJsonObject
                // 날짜 탭 맨 앞의 '전날 밤' 방송 제외
                if (str(p, "sdate") != dateVal) { prev++; continue }
                val t = str(p, "stime").ifEmpty { "00:00" }
                if (!TIME_RE.matches(t)) continue
                // 02:00 ~ 04:59 방송 제외
                if (t.substring(0, 2).toInt() in 2..4) { early++; continue }
                val dt = "$dateVal $t"
                rows += Row(cleanCode(p.get("goodsNo")), dt, cleanName(str(p, "name"))); n++
                // '함께 방송하는 상품' (relatedAdd = '함께 사면 좋은 상품'은 제외)
                val related = p.get("related")
                if (related != null && related.isJsonArray) {
                    for (re in related.asJsonArray) {
                        val r = re.asJsonObject
                        rows += Row(cleanCode(r.get("goodsNo")), dt, cleanName(str(r, "name"))); n++
                    }
                }
            }
            log("[${i + 1}/$COLLECT_DAYS] $dateVal: ${n}건 (전날 밤 ${prev}건, 02~04시 ${early}건 제외)")
        }
        return rows
    }

    private fun fetchLive(bdDate: String, log: (String) -> Unit, retries: Int = 3): JsonArray {
        var last: Exception? = null
        for (attempt in 1..retries) {
            try {
                val (status, text) = http("GET", LIVE_URL + bdDate, LOTTE_HEADERS)
                if (status != 200) throw Exception("HTTP $status")
                val data = JsonParser.parseString(text).asJsonObject
                val code = data.getAsJsonObject("header")?.get("resultCode")?.asString
                if (code != "0000") throw Exception("resultCode=$code")
                val prod = data.getAsJsonObject("body")?.get("prod")
                return if (prod != null && prod.isJsonArray) prod.asJsonArray else JsonArray()
            } catch (e: Exception) {
                last = e
                log("  $bdDate 요청 실패 ($attempt/$retries): ${e.message}")
                Thread.sleep(3000L * attempt)
            }
        }
        throw Exception("수집 실패: ${last?.message}")
    }

    private fun str(o: JsonObject, key: String): String {
        val e = o.get(key)
        return if (e == null || e.isJsonNull) "" else e.asString
    }

    /** 파이썬 clean_product_code: 숫자만 남겨 정수로 (앞자리 0 제거). */
    fun cleanCode(e: JsonElement?): String {
        if (e == null || e.isJsonNull) return "코드없음"
        val digits = e.asString.filter { it in '0'..'9' }
        return if (digits.isEmpty()) "코드없음" else digits.toBigInteger().toString()
    }

    /** 파이썬 " ".join(name.split()) or "상품명 없음" */
    fun cleanName(name: String): String =
        name.split { it.isWhitespace() }.filter { it.isNotEmpty() }.joinToString(" ")
            .ifEmpty { "상품명 없음" }

    private inline fun String.split(pred: (Char) -> Boolean): List<String> {
        val out = mutableListOf<String>(); val sb = StringBuilder()
        for (c in this) { if (pred(c)) { out += sb.toString(); sb.clear() } else sb.append(c) }
        out += sb.toString(); return out
    }

    // ---------------------------------------------------------------- data.json 병합

    private val gson = GsonBuilder().setPrettyPrinting().disableHtmlEscaping().serializeNulls().create()

    /**
     * 파이썬 save_to_data_json 과 같은 병합:
     * 마스터 상품은 그대로, 이번에 수집한 날짜만 교체, 수집 못 한 오늘 이후 날짜는 유지.
     */
    fun merge(dataText: String, rows: List<Row>, today: String): String {
        val data = JsonParser.parseString(dataText).asJsonObject
        val items = data.getAsJsonArray("items") ?: JsonArray()

        val masters = items.filter { isMaster(it) }
        val newSchedules = rows.map { r ->
            JsonObject().apply {
                addProperty("code", r.code)
                addProperty("image", "")
                addProperty("brand", "")
                addProperty("name", r.name)
                addProperty("category", "")
                addProperty("colors", "")
                addProperty("sizes", "")
                addProperty("date", r.date)
                addProperty("dateKey", r.date.substringBefore(' '))
                addProperty("location", "-")
                addProperty("isMaster", false)
            }
        }
        val scrapedDates = rows.map { it.date.substringBefore(' ') }.toSet()
        val kept = items.filter { i ->
            if (!i.isJsonObject || isTruthy(i.asJsonObject.get("isMaster"))) return@filter false
            val dk = i.asJsonObject.get("dateKey")
            val key = if (dk == null || dk.isJsonNull) "" else dk.asString
            key.isNotEmpty() && key >= today && key !in scrapedDates
        }
        val sorted = (kept + newSchedules).sortedBy { dateOf(it) } // 안정 정렬 (파이썬 sorted 와 동일)

        val out = JsonArray()
        masters.forEach { out.add(it) }
        sorted.forEach { out.add(it) }
        data.add("items", out)
        return gson.toJson(data)
    }

    private fun isMaster(e: JsonElement): Boolean {
        val m = if (e.isJsonObject) e.asJsonObject.get("isMaster") else null
        return m != null && m.isJsonPrimitive && m.asJsonPrimitive.isBoolean && m.asBoolean
    }

    private fun isTruthy(e: JsonElement?): Boolean {
        if (e == null || e.isJsonNull) return false
        val p = e.asJsonPrimitive
        return when {
            p.isBoolean -> p.asBoolean
            p.isString -> p.asString.isNotEmpty()
            p.isNumber -> p.asDouble != 0.0
            else -> true
        }
    }

    private fun dateOf(e: JsonElement): String {
        val d = if (e.isJsonObject) e.asJsonObject.get("date") else null
        return if (d == null || d.isJsonNull) "" else d.asString
    }

    // ---------------------------------------------------------------- GitHub 업로드

    fun run(token: String, log: (String) -> Unit): Result {
        val rows = scrape(log)
        if (rows.isEmpty()) throw Exception("수집된 편성이 없습니다. (업로드하지 않음)")
        val days = rows.map { it.date.substringBefore(' ') }.distinct().sorted()
        log("수집 ${rows.size}건 (${days.size}일)")
        if (days.size < 2) log("⚠️ ${days.size}일치만 수집됨 (목표 ${COLLECT_DAYS}일)")

        log("GitHub에서 data.json 받는 중...")
        val (sha, current) = getDataJson(token)
        val updated = merge(current, rows, todayKst().toString())
        if (updated == current) {
            log("변경 사항 없음 - 업로드 생략")
            return Result(rows.size, days, false)
        }
        log("GitHub에 올리는 중...")
        putDataJson(token, sha, updated)
        log("완료: GitHub에 올렸습니다 (사이트는 잠시 뒤 자동 배포)")
        return Result(rows.size, days, true)
    }

    private fun ghHeaders(token: String, accept: String = "application/vnd.github+json") = mapOf(
        "Authorization" to "Bearer $token",
        "Accept" to accept,
        "X-GitHub-Api-Version" to "2022-11-28",
        "User-Agent" to "lotte-schedule-android",
    )

    private val contentsUrl = "https://api.github.com/repos/$OWNER/$REPO/contents/$DATA_PATH"

    private fun getDataJson(token: String): Pair<String, String> {
        val (status, text) = http("GET", "$contentsUrl?ref=$BRANCH", ghHeaders(token))
        if (status == 401) throw Exception("GitHub 토큰이 올바르지 않습니다 (401)")
        if (status == 403 || status == 404) throw Exception("GitHub 저장소 접근 권한이 없습니다 ($status). 토큰 권한을 확인하세요")
        if (status != 200) throw Exception("GitHub data.json 읽기 실패 (HTTP $status)")
        val o = JsonParser.parseString(text).asJsonObject
        val sha = o.get("sha").asString
        val content = o.get("content")?.takeIf { !it.isJsonNull }?.asString.orEmpty()
        val body = if (content.isNotBlank() && o.get("encoding")?.asString == "base64") {
            String(Base64.getMimeDecoder().decode(content), Charsets.UTF_8)
        } else {
            // 1MB가 넘으면 content가 비어 오므로 원본을 따로 받는다.
            val (s2, raw) = http("GET", "$contentsUrl?ref=$BRANCH", ghHeaders(token, "application/vnd.github.raw"))
            if (s2 != 200) throw Exception("GitHub data.json 원본 읽기 실패 (HTTP $s2)")
            raw
        }
        return sha to body
    }

    private fun putDataJson(token: String, sha: String, text: String) {
        val payload = JsonObject().apply {
            addProperty("message", "chore: auto update schedule to data.json (Android)")
            addProperty("content", Base64.getEncoder().encodeToString(text.toByteArray(Charsets.UTF_8)))
            addProperty("sha", sha)
            addProperty("branch", BRANCH)
        }
        val (status, resp) = http("PUT", contentsUrl, ghHeaders(token), payload.toString())
        if (status == 409 || status == 422) throw Exception("GitHub의 data.json이 그새 바뀌었습니다. 다시 실행해 주세요 ($status)")
        if (status == 401 || status == 403 || status == 404)
            throw Exception("GitHub 쓰기 권한이 없습니다 ($status). 토큰에 Contents 읽기/쓰기 권한이 있는지 확인하세요")
        if (status !in 200..201) throw Exception("GitHub 업로드 실패 (HTTP $status) ${resp.take(200)}")
    }

    // ---------------------------------------------------------------- HTTP

    private fun http(method: String, url: String, headers: Map<String, String>, body: String? = null): Pair<Int, String> {
        val c = URL(url).openConnection() as HttpURLConnection
        try {
            c.requestMethod = method
            c.connectTimeout = 30_000
            c.readTimeout = 60_000
            headers.forEach { (k, v) -> c.setRequestProperty(k, v) }
            if (body != null) {
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                c.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
            }
            val status = c.responseCode
            val stream: InputStream? = if (status >= 400) c.errorStream else c.inputStream
            val text = stream?.use { String(it.readBytes(), Charsets.UTF_8) } ?: ""
            return status to text
        } finally {
            c.disconnect()
        }
    }
}
