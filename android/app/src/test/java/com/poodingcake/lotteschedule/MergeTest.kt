package com.poodingcake.lotteschedule

import com.google.gson.JsonParser
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/**
 * 앱이 만드는 data.json 이 파이썬(update_schedule.py)이 만든 것과 글자 단위로 같은지 확인한다.
 * 저장소의 실제 data.json 을 읽어, 그 안의 편성을 그대로 다시 병합하면 원본과 똑같아야 한다.
 */
class MergeTest {
    private val dataFile = File("../../frontend/public/data.json")

    private fun scheduleRows(text: String): Pair<List<Updater.Row>, String> {
        val items = JsonParser.parseString(text).asJsonObject.getAsJsonArray("items")
        val rows = items.map { it.asJsonObject }
            .filter { !(it.get("isMaster")?.asBoolean ?: false) }
            .map { Updater.Row(it.get("code").asString, it.get("date").asString, it.get("name").asString) }
        val firstDay = rows.minOf { it.date.substringBefore(' ') }
        return rows to firstDay
    }

    @Test
    fun remergeIsByteIdenticalToPythonOutput() {
        val original = dataFile.readText(Charsets.UTF_8)
        val (rows, firstDay) = scheduleRows(original)
        assertTrue("편성 데이터가 있어야 함", rows.isNotEmpty())
        val merged = Updater.merge(original, rows, firstDay)
        assertEquals(original, merged)
    }

    @Test
    fun replacesOnlyScrapedDatesAndKeepsMasters() {
        val original = dataFile.readText(Charsets.UTF_8)
        val (rows, firstDay) = scheduleRows(original)
        val oneDay = rows.first().date.substringBefore(' ')
        val fresh = listOf(Updater.Row("12345678", "$oneDay 10:00", "테스트 상품"))
        val merged = JsonParser.parseString(Updater.merge(original, fresh, firstDay)).asJsonObject
        val items = merged.getAsJsonArray("items").map { it.asJsonObject }
        val masters = items.count { it.get("isMaster")?.asBoolean == true }
        val origMasters = JsonParser.parseString(original).asJsonObject.getAsJsonArray("items")
            .count { it.asJsonObject.get("isMaster")?.asBoolean == true }
        assertEquals(origMasters, masters)
        val thatDay = items.filter { it.get("dateKey")?.let { d -> !d.isJsonNull && d.asString == oneDay } == true }
        assertEquals(1, thatDay.size)
        assertEquals("테스트 상품", thatDay[0].get("name").asString)
        val otherDays = rows.count { it.date.substringBefore(' ') != oneDay }
        assertEquals(masters + 1 + otherDays, items.size)
    }

    @Test
    fun cleansCodesAndNames() {
        assertEquals("5000735986101", Updater.cleanCode(JsonParser.parseString("5000735986101")))
        assertEquals("12922197", Updater.cleanCode(JsonParser.parseString("\"0012922197\"")))
        assertEquals("코드없음", Updater.cleanCode(null))
        assertEquals("[브이티] ★1등★ VT", Updater.cleanName("  [브이티] ★1등★  VT "))
        assertEquals("상품명 없음", Updater.cleanName("   "))
    }
}
