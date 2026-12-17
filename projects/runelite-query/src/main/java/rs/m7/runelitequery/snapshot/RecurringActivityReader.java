package rs.m7.runelitequery.snapshot;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import net.runelite.api.Client;
import net.runelite.api.Quest;
import net.runelite.api.QuestState;
import net.runelite.api.gameval.InterfaceID;
import net.runelite.api.gameval.VarbitID;
import net.runelite.api.widgets.Widget;
import net.runelite.client.util.Text;

final class RecurringActivityReader
{
	private final Client client;

	RecurringActivityReader(Client client)
	{
		this.client = client;
	}

	JsonObject read(int region)
	{
		JsonObject result = new JsonObject();
		result.add("miscellania", kingdom(region));
		result.add("tearsOfGuthix", tears());
		JsonObject daily = new JsonObject();
		claim(daily, "zaffBattlestaves", VarbitID.VARROCK_DIARY_EASY_COMPLETE, VarbitID.ZAFF_LAST_CLAIMED);
		claim(daily, "ardougneEssence", VarbitID.ARDOUGNE_DIARY_MEDIUM_COMPLETE, VarbitID.ARDOUGNE_FREE_ESSENCE);
		claim(daily, "lundailRunes", VarbitID.WILDERNESS_DIARY_EASY_COMPLETE, VarbitID.LUNDAIL_LAST_CLAIMED);
		claim(daily, "seersFlax", VarbitID.KANDARIN_DIARY_EASY_COMPLETE, VarbitID.SEERS_FREE_FLAX);
		claim(daily, "rantzArrows", VarbitID.WESTERN_DIARY_EASY_COMPLETE, VarbitID.WESTERN_RANTZ_ARROWS);
		claim(daily, "kourendDynamite", VarbitID.KOUREND_DIARY_MEDIUM_COMPLETE, VarbitID.KOUREND_FREE_DYNAMITE);
		result.add("dailyClaims", daily);
		return result;
	}

	private void claim(JsonObject daily, String key, int diary, int flag)
	{
		daily.addProperty(key, client.getVarbitValue(diary) != 1 ? "locked"
			: client.getVarbitValue(flag) == 0 ? "unclaimed" : "claimed");
	}

	private JsonObject kingdom(int region)
	{
		JsonObject result = new JsonObject();
		// Off-island values can be unsynchronised, including a misleading zero coffer.
		if (region != 10044 && region != 10300)
		{
			result.addProperty("availability", "unavailable");
			result.addProperty("reason", "outside_kingdom");
			return result;
		}
		if (Quest.THRONE_OF_MISCELLANIA.getState(client) != QuestState.FINISHED)
		{
			result.addProperty("availability", "unavailable");
			return result;
		}
		result.addProperty("availability", "current");
		result.addProperty("approvalPercent", client.getVarbitValue(VarbitID.MISC_APPROVAL) * 100 / 127);
		result.addProperty("cofferCoins", client.getVarbitValue(VarbitID.MISC_COFFERS));
		JsonObject workers = new JsonObject();
		workers.addProperty("wood", client.getVarbitValue(VarbitID.MISC_POINTS_WOOD));
		workers.addProperty("herbsOrFlax", client.getVarbitValue(VarbitID.MISC_POINTS_HERB));
		workers.addProperty("fishing", client.getVarbitValue(VarbitID.MISC_POINTS_FISH));
		workers.addProperty("mining", client.getVarbitValue(VarbitID.MISC_POINTS_MINE));
		workers.addProperty("hardwood", client.getVarbitValue(VarbitID.MISC_POINTS_RAREWOOD));
		workers.addProperty("farming", client.getVarbitValue(VarbitID.MISC_POINTS_FARM));
		result.add("workerPoints", workers);
		return result;
	}

	private JsonObject tears()
	{
		JsonObject result = new JsonObject();
		result.addProperty("availability", "unavailable");
		result.addProperty("countdownRaw", client.getVarbitValue(VarbitID.TOG_COUNTDOWN));
		Widget title = client.getWidget(InterfaceID.Questjournal.TITLE);
		Widget layer = client.getWidget(InterfaceID.Questjournal.TEXTLAYER);
		if (title == null || layer == null || title.isHidden() || layer.isHidden()
			|| !Quest.TEARS_OF_GUTHIX.getName().equalsIgnoreCase(Text.removeTags(title.getText()).trim()))
		{
			result.addProperty("reason", "open_tears_of_guthix_journal");
			return result;
		}
		// The journal checks XP or quest points as well as the weekly cooldown.
		JsonArray lines = new JsonArray();
		for (Widget child : layer.getDynamicChildren())
		{
			if (child == null || child.isHidden()) continue;
			String line = Text.removeTags(child.getText().replace("<br>", " ")).trim();
			if (!line.isEmpty()) lines.add(line.substring(0, Math.min(512, line.length())));
			if (lines.size() == 64) break;
		}
		if (lines.size() > 0)
		{
			result.addProperty("availability", "current");
			result.add("journalLines", lines);
		}
		return result;
	}
}
