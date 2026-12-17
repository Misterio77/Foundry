package rs.m7.runelitequery.snapshot;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import net.runelite.api.Client;
import net.runelite.api.Quest;
import net.runelite.api.QuestState;
import net.runelite.api.gameval.InterfaceID;
import net.runelite.api.gameval.VarPlayerID;
import net.runelite.api.gameval.VarbitID;
import net.runelite.api.widgets.Widget;
import net.runelite.client.config.ConfigManager;
import net.runelite.client.util.Text;

final class RecurringActivityReader
{
	private static final String GROUP = "runeliteQuery";
	private static final String TEARS_KEY = "lastTearsRun";
	private static final String COLLECTION_KEY = "lastKingdomCollection";
	private final Client client;
	private final ConfigManager config;

	RecurringActivityReader(Client client, ConfigManager config)
	{
		this.client = client;
		this.config = config;
	}

	void recordKingdomCollection()
	{
		config.setRSProfileConfiguration(GROUP, COLLECTION_KEY, Instant.now());
	}

	static JsonObject collectionHistory(Instant last, Instant now)
	{
		JsonObject history = new JsonObject();
		if (last == null || last.isAfter(now))
		{
			history.addProperty("availability", "unavailable");
			return history;
		}
		history.addProperty("availability", "observed");
		history.addProperty("observedAt", last.toEpochMilli());
		history.addProperty("elapsedDays", Duration.between(last, now).toDays());
		return history;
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
		Instant last = config == null ? null : config.getRSProfileConfiguration(GROUP, COLLECTION_KEY, Instant.class);
		result.add("lastObservedCollection", collectionHistory(last, Instant.now()));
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

	void recordTearsRun()
	{
		// Keep the timestamp and both baselines together across profile syncs.
		config.setRSProfileConfiguration(GROUP, TEARS_KEY, System.currentTimeMillis() + ":"
			+ client.getOverallExperience() + ":" + client.getVarpValue(VarPlayerID.QP));
	}

	static JsonObject tearsHistory(String saved, Instant now, long xp, int qp)
	{
		JsonObject history = new JsonObject();
		history.addProperty("availability", "unavailable");
		if (saved == null) return history;
		String[] parts = saved.split(":", -1);
		if (parts.length != 3) return history;
		try
		{
			Instant last = Instant.ofEpochMilli(Long.parseLong(parts[0]));
			long baseXp = Long.parseLong(parts[1]);
			int baseQp = Integer.parseInt(parts[2]);
			if (!last.isAfter(Instant.EPOCH) || last.isAfter(now) || baseXp <= 0 || baseQp <= 0
				|| xp < baseXp || qp < baseQp) return history;

			Instant reset = last.truncatedTo(ChronoUnit.DAYS).plus(7, ChronoUnit.DAYS);
			boolean progress = xp - baseXp >= 100_000 || qp > baseQp;
			history.addProperty("availability", "observed");
			history.addProperty("observedAt", last.toEpochMilli());
			history.addProperty("elapsedDays", Duration.between(last, now).toDays());
			history.addProperty("estimatedResetAt", reset.toEpochMilli());
			history.addProperty("xpGained", xp - baseXp);
			history.addProperty("questPointsGained", qp - baseQp);
			history.addProperty("estimatedEligible", !now.isBefore(reset) && progress);
		}
		catch (NumberFormatException ignored)
		{
			// An invalid profile value must not hide the live journal or daily claims.
		}
		return history;
	}

	private JsonObject tears()
	{
		JsonObject result = new JsonObject();
		String saved = config == null ? null : config.getRSProfileConfiguration(GROUP, TEARS_KEY, String.class);
		result.add("lastObservedRun", tearsHistory(saved, Instant.now(),
			client.getOverallExperience(), client.getVarpValue(VarPlayerID.QP)));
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
