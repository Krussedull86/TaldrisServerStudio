// Server-only bridge. Data goes out as files; commands come in only when AllowCommands is on.
class CDSModConfig
{
    string BridgeId;
    bool Enabled = false;
    int IntervalSeconds = 5;
    bool CollectPlayers = true;
    bool CollectNames = false;
    bool CollectIds = false;
    bool ScanLoot = false;
    int LootRadius = 75;
    bool CollectEvents = true;
    bool AllowCommands = false;
};
class CDSEventBatch
{
    int CDSSchema = 1;
    string CDSBridgeId;
    string CDSSession;
    int CDSBatch;
    float CDSUptime;
    int CDSDropped;
    ref array<ref ServerLabEvent> CDSEvents = new array<ref ServerLabEvent>;
};
class CDSCommand
{
    string CDSBridgeId;
    string CDSId;
    string CDSCommandName;
    string CDSArgument;
};
class CDSCommandResult
{
    string CDSBridgeId;
    string CDSId;
    bool CDSDone;
    string CDSText;
};
class CDSPlayerSample
{
    int CDSSlot;
    string CDSName;
    string CDSId;
    float CDSX;
    float CDSZ;
    float CDSHealth;
    int CDSPing;
};
class CDSLootSample
{
    string CDSType;
    float CDSX;
    float CDSZ;
};
class CDSSnapshot
{
    int CDSSchema = 1;
    string CDSBridgeId;
    string CDSSession;
    int CDSSequence;
    float CDSUptime;
    string CDSWorldName;
    int CDSWorldSize;
    float CDSEngineFps;
    float CDSEngineMinFps;
    float CDSEngineMaxFps;
    float CDSUpdateFps;
    float CDSUpdateFpsMin;
    float CDSUpdateFpsMax;
    float CDSMeanFrameMs;
    float CDSPeakFrameMs;
    int CDSSlowFrames;
    int CDSPlayerCount;
    ref array<ref CDSPlayerSample> CDSPlayers = new array<ref CDSPlayerSample>;
    ref array<ref CDSLootSample> CDSLoot = new array<ref CDSLootSample>;
    int CDSLootRadius;
    float CDSLootX;
    float CDSLootZ;
    float CDSLootAge;
    int CDSInfected;
    int CDSVehicles;
    bool CDSLootTruncated;
    int CDSApiVersion = 1;
    bool CDSCommandsAllowed;
    ref array<string> CDSCommands = new array<string>;
    ref array<ref ServerLabMetric> CDSMetrics = new array<ref ServerLabMetric>;
    ref array<ref ServerLabVehicle> CDSVehicleList = new array<ref ServerLabVehicle>;
};
modded class MissionServer
{
    protected ref CDSModConfig m_CDSConfig;
    protected float m_CDSWindow;
    protected int m_CDSFrames;
    protected float m_CDSPeak;
    protected int m_CDSSlow;
    protected float m_CDSSecond;
    protected int m_CDSSecondFrames;
    protected float m_CDSFpsMin;
    protected float m_CDSFpsMax;
    protected int m_CDSSequence;
    protected string m_CDSSession;
    protected ref array<ref CDSLootSample> m_CDSLoot = new array<ref CDSLootSample>;
    protected float m_CDSLastScan;
    protected vector m_CDSScanPosition;
    protected int m_CDSScanIndex;
    protected int m_CDSInfected;
    protected int m_CDSVehicles;
    protected bool m_CDSTruncated;
    protected int m_CDSBatch;
    protected float m_CDSCommandWait;

    override void OnInit()
    {
        super.OnInit();
        MakeDirectory("$profile:CDSTelemetry");
        m_CDSConfig = new CDSModConfig;
        string error;
        if (!JsonFileLoader<CDSModConfig>.LoadFile("$profile:CDSTelemetry/config.json", m_CDSConfig, error))
        {
            Print("[CDS Telemetry] Configure and install the bridge from Server Studio before use.");
            m_CDSConfig.Enabled = false;
        }
        m_CDSConfig.IntervalSeconds = Math.Clamp(m_CDSConfig.IntervalSeconds, 2, 60);
        m_CDSConfig.LootRadius = Math.Clamp(m_CDSConfig.LootRadius, 25, 200);
        m_CDSSession = Math.RandomInt(1, 2000000000).ToString();
        bool active = m_CDSConfig.Enabled && m_CDSConfig.CollectEvents;
        ServerLabApi.SetActive(active);
        ServerLabApi.SetPrivacy(m_CDSConfig.CollectNames, m_CDSConfig.CollectIds);
        ServerLabApi.RegisterCommand("ping");
        ServerLabApi.RegisterCommand("overcast");
        ServerLabApi.RegisterCommand("fog");
        ServerLabApi.RegisterCommand("time");
        ServerLabApi.RegisterCommand("spawn");
        ServerLabApi.RegisterCommand("rain");
        ServerLabApi.RegisterCommand("teleport");
        ServerLabApi.RegisterCommand("horde");
        ServerLabApi.RegisterCommand("heal");
        // A command left from before the start must not run now.
        DeleteFile("$profile:CDSTelemetry/command.json");
        Print("[CDS Telemetry] ServerLab API " + ServerLabApi.VERSION.ToString() + " loaded. Events: " + active.ToString() + ", commands: " + m_CDSConfig.AllowCommands.ToString());
    }

    override void InvokeOnConnect(PlayerBase player, PlayerIdentity identity)
    {
        super.InvokeOnConnect(player, identity);
        if (player)
            ServerLabApi.Event("game", "player_connect", player.GetPosition());
    }

    override void InvokeOnDisconnect(PlayerBase player)
    {
        if (player)
            ServerLabApi.Event("game", "player_disconnect", player.GetPosition());
        super.InvokeOnDisconnect(player);
    }

    protected void CDSWriteEvents()
    {
        CDSEventBatch batch = new CDSEventBatch;
        batch.CDSDropped = ServerLabApi.TakeEvents(batch.CDSEvents, 200);
        if (batch.CDSEvents.Count() == 0)
            return;
        m_CDSBatch++;
        batch.CDSBridgeId = m_CDSConfig.BridgeId;
        batch.CDSSession = m_CDSSession;
        batch.CDSBatch = m_CDSBatch;
        batch.CDSUptime = GetGame().GetTickTime();
        string error;
        // A ring of files: bounded on disk, and the reader can be away for a while without losing events.
        string output = "$profile:CDSTelemetry/events" + (m_CDSBatch % 120).ToString() + ".json";
        if (!JsonFileLoader<CDSEventBatch>.SaveFile(output, batch, error))
            Print("[CDS Telemetry] Event write failed: " + error);
    }

    // Argument: "ClassName PlayerName". The item is placed on the ground two metres in front of that player.
    // The one online player whose name contains the text (case ignored); an exact name wins.
    protected Man CDSFindPlayer(string wanted)
    {
        wanted.TrimInPlace();
        wanted.ToLower();
        if (wanted == "")
            return null;
        array<Man> players = new array<Man>;
        GetGame().GetPlayers(players);
        Man found;
        int matches = 0;
        foreach (Man man : players)
        {
            if (!man || !man.GetIdentity())
                continue;
            string name = man.GetIdentity().GetName();
            name.ToLower();
            if (name == wanted)
                return man;
            if (name.IndexOf(wanted) >= 0)
            {
                found = man;
                matches++;
            }
        }
        if (matches == 1)
            return found;
        return null;
    }

    // Splits "first rest": the first word and everything after it.
    protected bool CDSSplit(string argument, out string first, out string rest)
    {
        argument.TrimInPlace();
        int gap = argument.IndexOf(" ");
        if (gap < 1)
            return false;
        first = argument.Substring(0, gap);
        rest = argument.Substring(gap + 1, argument.Length() - gap - 1);
        rest.TrimInPlace();
        return rest != "";
    }

    protected Object CDSPlace(string type, vector spot)
    {
        spot[1] = GetGame().SurfaceY(spot[0], spot[2]);
        // Infected and animals need their AI started, or they only stand there.
        int flags = ECE_PLACE_ON_SURFACE;
        if (GetGame().IsKindOf(type, "DZ_LightAI"))
            flags = ECE_PLACE_ON_SURFACE | ECE_INITAI | ECE_EQUIP_ATTACHMENTS;
        return GetGame().CreateObjectEx(type, spot, flags);
    }

    // "ClassName PlayerName": one item two metres in front of the player.
    protected string CDSSpawn(string argument)
    {
        string type, wanted;
        if (!CDSSplit(argument, type, wanted))
            return "Give a class name and a player name.";
        if (!GetGame().ConfigIsExisting("CfgVehicles " + type))
            return "No item called " + type + ".";
        Man man = CDSFindPlayer(wanted);
        if (!man)
            return "No single player named " + wanted + " on the server.";
        if (!CDSPlace(type, man.GetPosition() + man.GetDirection() * 2))
            return "The game could not create " + type + ".";
        return type + " placed by " + man.GetIdentity().GetName() + ".";
    }

    // "count PlayerName": infected in a ring 20-40 m around the player.
    protected string CDSHorde(string argument)
    {
        string first, wanted;
        if (!CDSSplit(argument, first, wanted))
            return "Give a count and a player name.";
        int count = Math.Clamp(first.ToInt(), 1, 30);
        Man man = CDSFindPlayer(wanted);
        if (!man)
            return "No single player named " + wanted + " on the server.";
        TStringArray kinds = {"ZmbM_CitizenASkinny_Brown", "ZmbM_HermitSkinny_Beige", "ZmbF_CitizenANormal_Blue", "ZmbM_FarmerFat_Green", "ZmbF_JournalistNormal_White", "ZmbM_SoldierNormal"};
        vector centre = man.GetPosition();
        int made = 0;
        for (int i = 0; i < count; i++)
        {
            float angle = Math.RandomFloat(0, Math.PI2);
            float distance = Math.RandomFloat(20, 40);
            vector spot = centre + Vector(Math.Cos(angle) * distance, 0, Math.Sin(angle) * distance);
            if (CDSPlace(kinds.GetRandomElement(), spot))
                made++;
        }
        return made.ToString() + " infected around " + man.GetIdentity().GetName() + ".";
    }

    // "x z PlayerName": moves the player to that spot on the ground.
    protected string CDSTeleport(string argument)
    {
        string first, rest, second, wanted;
        if (!CDSSplit(argument, first, rest) || !CDSSplit(rest, second, wanted))
            return "Give x, z and a player name.";
        float x = first.ToFloat();
        float z = second.ToFloat();
        float size = GetGame().GetWorld().GetWorldSize();
        if (x <= 0 || z <= 0 || x >= size || z >= size)
            return "That spot is outside the map.";
        Man man = CDSFindPlayer(wanted);
        if (!man)
            return "No single player named " + wanted + " on the server.";
        PlayerBase player = PlayerBase.Cast(man);
        if (player && player.GetParent())
            return man.GetIdentity().GetName() + " is in a vehicle; ask them to get out first.";
        man.SetPosition(Vector(x, GetGame().SurfaceY(x, z), z));
        return man.GetIdentity().GetName() + " moved to " + Math.Round(x).ToString() + ", " + Math.Round(z).ToString() + ".";
    }

    // "PlayerName": full health, blood, food and water, no bleeding.
    protected string CDSHeal(string wanted)
    {
        PlayerBase player = PlayerBase.Cast(CDSFindPlayer(wanted));
        if (!player)
            return "No single player named " + wanted + " on the server.";
        player.SetHealthMax("", "Health");
        player.SetHealthMax("", "Blood");
        player.SetHealthMax("", "Shock");
        player.GetStatEnergy().Set(player.GetStatEnergy().GetMax());
        player.GetStatWater().Set(player.GetStatWater().GetMax());
        if (player.GetBleedingManagerServer())
            player.GetBleedingManagerServer().RemoveAllSources();
        return player.GetIdentity().GetName() + " healed.";
    }

    protected void CDSReadCommand()
    {
        string file = "$profile:CDSTelemetry/command.json";
        if (!FileExist(file))
            return;
        CDSCommand command = new CDSCommand;
        string error;
        bool loaded = JsonFileLoader<CDSCommand>.LoadFile(file, command, error);
        // Deleted before it runs, so a command that fails can never repeat.
        if (!DeleteFile(file) || !loaded || command.CDSBridgeId != m_CDSConfig.BridgeId)
            return;
        CDSCommandResult result = new CDSCommandResult;
        result.CDSBridgeId = command.CDSBridgeId;
        result.CDSId = command.CDSId;
        if (!ServerLabApi.IsRegistered(command.CDSCommandName))
            result.CDSText = "Unknown command.";
        else
        {
            Print("[CDS Telemetry] Command: " + command.CDSCommandName);
            result.CDSDone = true;
            result.CDSText = "Sent to the server mods.";
            float value = Math.Clamp(command.CDSArgument.ToFloat(), 0, 1);
            if (command.CDSCommandName == "ping")
                result.CDSText = "ServerLab API " + ServerLabApi.VERSION.ToString();
            else if (command.CDSCommandName == "overcast")
            {
                GetGame().GetWeather().GetOvercast().Set(value, 60, 600);
                result.CDSText = "Overcast changes to " + value.ToString() + " within a minute.";
            }
            else if (command.CDSCommandName == "fog")
            {
                GetGame().GetWeather().GetFog().Set(value, 60, 600);
                result.CDSText = "Fog changes to " + value.ToString() + " within a minute.";
            }
            else if (command.CDSCommandName == "time")
            {
                // Argument: hour of day 0-23, the date stays.
                int hour = Math.Clamp(command.CDSArgument.ToInt(), 0, 23);
                int year, month, day, oldHour, minute;
                GetGame().GetWorld().GetDate(year, month, day, oldHour, minute);
                GetGame().GetWorld().SetDate(year, month, day, hour, 0);
                result.CDSText = "Time set to " + hour.ToString() + ":00.";
            }
            else if (command.CDSCommandName == "spawn")
                result.CDSText = CDSSpawn(command.CDSArgument);
            else if (command.CDSCommandName == "rain")
            {
                GetGame().GetWeather().GetRain().Set(value, 60, 600);
                result.CDSText = "Rain changes to " + value.ToString() + " within a minute (needs enough overcast).";
            }
            else if (command.CDSCommandName == "teleport")
                result.CDSText = CDSTeleport(command.CDSArgument);
            else if (command.CDSCommandName == "horde")
                result.CDSText = CDSHorde(command.CDSArgument);
            else if (command.CDSCommandName == "heal")
                result.CDSText = CDSHeal(command.CDSArgument);
            else
                ServerLabApi.OnCommand().Invoke(command.CDSCommandName, command.CDSArgument);
        }
        if (!JsonFileLoader<CDSCommandResult>.SaveFile("$profile:CDSTelemetry/result.json", result, error))
            Print("[CDS Telemetry] Result write failed: " + error);
    }

    override void OnUpdate(float timeslice)
    {
        super.OnUpdate(timeslice);
        if (!GetGame().IsServer() || !m_CDSConfig || !m_CDSConfig.Enabled || m_CDSConfig.BridgeId == "")
            return;
        // Most server frames take under 1 ms and arrive as 0 here; they still count as frames.
        if (timeslice < 0)
            return;
        if (m_CDSConfig.AllowCommands)
        {
            m_CDSCommandWait += timeslice;
            if (m_CDSCommandWait >= 1)
            {
                m_CDSCommandWait = 0;
                CDSReadCommand();
            }
        }
        m_CDSWindow += timeslice;
        m_CDSFrames++;
        // Server FPS per whole second, so a short drop shows as the lowest second of the period.
        m_CDSSecond += timeslice;
        m_CDSSecondFrames++;
        if (m_CDSSecond >= 1)
        {
            float second = m_CDSSecondFrames / m_CDSSecond;
            if (m_CDSFpsMax == 0 || second < m_CDSFpsMin)
                m_CDSFpsMin = second;
            if (second > m_CDSFpsMax)
                m_CDSFpsMax = second;
            m_CDSSecond = 0;
            m_CDSSecondFrames = 0;
        }
        if (timeslice > m_CDSPeak)
            m_CDSPeak = timeslice;
        if (timeslice > 0.05)
            m_CDSSlow++;
        if (m_CDSWindow < m_CDSConfig.IntervalSeconds)
            return;
        CDSWriteSnapshot();
        CDSWriteEvents();
        m_CDSWindow = 0;
        m_CDSFrames = 0;
        m_CDSPeak = 0;
        m_CDSSlow = 0;
        m_CDSFpsMin = 0;
        m_CDSFpsMax = 0;
    }

    protected void CDSWriteSnapshot()
    {
        CDSSnapshot sample = new CDSSnapshot;
        sample.CDSBridgeId = m_CDSConfig.BridgeId;
        sample.CDSSession = m_CDSSession;
        m_CDSSequence++;
        sample.CDSSequence = m_CDSSequence;
        sample.CDSUptime = GetGame().GetTickTime();
        sample.CDSWorldName = GetGame().GetWorldName();
        sample.CDSWorldSize = GetGame().GetWorld().GetWorldSize();
        sample.CDSEngineFps = GetGame().GetAvgFPS(64);
        sample.CDSEngineMinFps = GetGame().GetMinFPS(64);
        sample.CDSEngineMaxFps = GetGame().GetMaxFPS(64);
        sample.CDSUpdateFps = m_CDSFrames / m_CDSWindow;
        sample.CDSUpdateFpsMin = m_CDSFpsMin;
        sample.CDSUpdateFpsMax = m_CDSFpsMax;
        sample.CDSMeanFrameMs = 1000 * m_CDSWindow / m_CDSFrames;
        sample.CDSPeakFrameMs = 1000 * m_CDSPeak;
        sample.CDSSlowFrames = m_CDSSlow;
        array<Man> players = new array<Man>;
        GetGame().GetPlayers(players);
        sample.CDSPlayerCount = players.Count();
        for (int index = 0; index < players.Count() && index < 128; index++)
        {
            PlayerBase player = PlayerBase.Cast(players[index]);
            if (!player || !player.GetIdentity())
                continue;
            if (m_CDSConfig.CollectPlayers)
            {
                CDSPlayerSample point = new CDSPlayerSample;
                vector position = player.GetPosition();
                point.CDSX = position[0];
                point.CDSZ = position[2];
                point.CDSSlot = player.GetIdentity().GetPlayerId();
                point.CDSName = "";
                if (m_CDSConfig.CollectNames)
                    point.CDSName = player.GetIdentity().GetName();
                if (m_CDSConfig.CollectIds)
                    point.CDSId = player.GetIdentity().GetPlainId();
                point.CDSHealth = player.GetHealth("", "Health");
                point.CDSPing = player.GetIdentity().GetPingAvg();
                sample.CDSPlayers.Insert(point);
            }
        }
        // Scan one rotating player area every 15 seconds, never the whole map.
        if (m_CDSConfig.ScanLoot && players.Count() > 0 && sample.CDSUptime - m_CDSLastScan >= 15)
        {
            m_CDSScanIndex = m_CDSScanIndex % players.Count();
            Man anchor = players[m_CDSScanIndex];
            m_CDSScanIndex++;
            if (anchor)
                CDSScanLoot(anchor.GetPosition(), sample.CDSUptime);
        }
        if (m_CDSConfig.ScanLoot && m_CDSLastScan > 0)
        {
            sample.CDSLoot = m_CDSLoot;
            sample.CDSLootRadius = m_CDSConfig.LootRadius;
            sample.CDSLootX = m_CDSScanPosition[0];
            sample.CDSLootZ = m_CDSScanPosition[2];
            sample.CDSLootAge = sample.CDSUptime - m_CDSLastScan;
            sample.CDSInfected = m_CDSInfected;
            sample.CDSVehicles = m_CDSVehicles;
            sample.CDSLootTruncated = m_CDSTruncated;
        }
        sample.CDSCommandsAllowed = m_CDSConfig.AllowCommands;
        ServerLabApi.CopyCommands(sample.CDSCommands);
        ServerLabApi.CopyMetrics(sample.CDSMetrics);
        ServerLabApi.CopyVehicles(sample.CDSVehicleList, 300);
        string error;
        string output = "$profile:CDSTelemetry/snapshot" + (m_CDSSequence % 2).ToString() + ".json";
        // Alternating files allow the reader to retain the other complete sample.
        if (!JsonFileLoader<CDSSnapshot>.SaveFile(output, sample, error))
            Print("[CDS Telemetry] Snapshot write failed: " + error);
    }

    protected void CDSScanLoot(vector center, float uptime)
    {
        m_CDSLoot.Clear();
        m_CDSInfected = 0;
        m_CDSVehicles = 0;
        m_CDSTruncated = false;
        m_CDSLastScan = uptime;
        m_CDSScanPosition = center;
        array<Object> objects = new array<Object>;
        array<CargoBase> cargo = new array<CargoBase>;
        GetGame().GetObjectsAtPosition3D(center, m_CDSConfig.LootRadius, objects, cargo);
        for (int index = 0; index < objects.Count() && index < 10000; index++)
        {
            Object obj = objects[index];
            if (!obj)
                continue;
            if (obj.IsKindOf("ZombieBase"))
                m_CDSInfected++;
            if (obj.IsKindOf("CarScript"))
                m_CDSVehicles++;
            ItemBase item = ItemBase.Cast(obj);
            if (!item || item.GetHierarchyParent())
                continue;
            if (m_CDSLoot.Count() >= 250)
            {
                m_CDSTruncated = true;
                continue;
            }
            CDSLootSample point = new CDSLootSample;
            vector position = item.GetPosition();
            point.CDSType = item.GetType();
            point.CDSX = position[0];
            point.CDSZ = position[2];
            m_CDSLoot.Insert(point);
        }
        if (objects.Count() > 10000)
            m_CDSTruncated = true;
    }
};
