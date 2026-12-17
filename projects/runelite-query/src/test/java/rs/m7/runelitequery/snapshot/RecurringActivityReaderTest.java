package rs.m7.runelitequery.snapshot;

import com.google.gson.JsonObject;
import java.lang.reflect.Proxy;
import java.time.Instant;
import net.runelite.api.Client;
import net.runelite.api.gameval.InterfaceID;
import net.runelite.api.gameval.VarbitID;
import net.runelite.api.widgets.Widget;
import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

public class RecurringActivityReaderTest
{
	@Test
	public void zeroFlagsDoNotImplyEligibility()
	{
		JsonObject result = read("Another quest");
		assertFalse(result.getAsJsonObject("miscellania").has("cofferCoins"));
		JsonObject tears = result.getAsJsonObject("tearsOfGuthix");
		assertEquals("unavailable", tears.get("availability").getAsString());
		assertFalse(tears.has("journalLines"));
		JsonObject daily = result.getAsJsonObject("dailyClaims");
		assertEquals("locked", daily.get("lundailRunes").getAsString());
		assertEquals("unclaimed", daily.get("zaffBattlestaves").getAsString());
		assertEquals("claimed", daily.get("ardougneEssence").getAsString());
	}

	@Test
	public void collectionAgeCountsFullDaysNotMidnights()
	{
		Instant last = Instant.parse("2026-01-01T23:59:00Z");
		JsonObject history = RecurringActivityReader.collectionHistory(last, last.plusSeconds(86460));
		assertEquals(1, history.get("elapsedDays").getAsInt());
		assertEquals(last.toEpochMilli(), history.get("observedAt").getAsLong());
		assertFalse(RecurringActivityReader.collectionHistory(last, last.minusSeconds(1)).has("elapsedDays"));
		assertFalse(read("").getAsJsonObject("miscellania").getAsJsonObject("lastObservedCollection").has("elapsedDays"));
	}

	@Test
	public void tearsRequiresMidnightAndEitherProgressThreshold()
	{
		String saved = Instant.parse("2026-01-01T23:59:00Z").toEpochMilli() + ":3000000000:80";
		Instant reset = Instant.parse("2026-01-08T00:00:00Z");
		assertFalse(RecurringActivityReader.tearsHistory(saved, reset.minusSeconds(1), 3_000_100_000L, 81)
			.get("estimatedEligible").getAsBoolean());
		assertFalse(RecurringActivityReader.tearsHistory(saved, reset, 3_000_099_999L, 80)
			.get("estimatedEligible").getAsBoolean());
		assertTrue(RecurringActivityReader.tearsHistory(saved, reset, 3_000_100_000L, 80)
			.get("estimatedEligible").getAsBoolean());
		assertTrue(RecurringActivityReader.tearsHistory(saved, reset, 3_000_000_000L, 81)
			.get("estimatedEligible").getAsBoolean());
		assertFalse(RecurringActivityReader.tearsHistory(saved, reset, 100, 81).has("estimatedEligible"));
		assertFalse(RecurringActivityReader.tearsHistory("bad:xp:qp", reset, 100, 81).has("estimatedEligible"));
		assertFalse(read("").getAsJsonObject("tearsOfGuthix").getAsJsonObject("lastObservedRun").has("estimatedEligible"));
	}

	@Test
	public void readsOnlyTearsJournal()
	{
		JsonObject tears = read("<col=ff0000>Tears of Guthix</col>").getAsJsonObject("tearsOfGuthix");
		assertEquals("current", tears.get("availability").getAsString());
		assertEquals("Return in 2 days", tears.getAsJsonArray("journalLines").get(0).getAsString());
	}

	private JsonObject read(String title)
	{
		Client client = (Client) Proxy.newProxyInstance(Client.class.getClassLoader(), new Class<?>[]{Client.class},
			(proxy, method, args) ->
			{
				if (method.getName().equals("getOverallExperience")) return 100L;
				if (method.getName().equals("getWidget"))
				{
					return (int) args[0] == InterfaceID.Questjournal.TITLE ? widget(title) : widget("");
				}
				int id = (int) args[0];
				return id == VarbitID.VARROCK_DIARY_EASY_COMPLETE || id == VarbitID.ARDOUGNE_DIARY_MEDIUM_COMPLETE
					|| id == VarbitID.ARDOUGNE_FREE_ESSENCE ? 1 : 0;
			});
		return new RecurringActivityReader(client, null).read(0);
	}

	private Widget widget(String text)
	{
		return (Widget) Proxy.newProxyInstance(Widget.class.getClassLoader(), new Class<?>[]{Widget.class},
			(proxy, method, args) ->
			{
				switch (method.getName())
				{
					case "isHidden": return false;
					case "getText": return text;
					case "getDynamicChildren": return new Widget[]{widget("Return in<br>2 days")};
					default: throw new AssertionError(method);
				}
			});
	}
}
