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
// One infected walking a route of checkpoints, steered by ServerLab until it sees someone.
class CDSWalker
{
    DayZInfected CDSZombie;
    ref array<vector> CDSPoints;
    int CDSNext;
    vector CDSLast;
    float CDSStuck;
    bool CDSRoad;
}

#ifdef EXPANSIONMODAI
// A group of spawned AI that stays peaceful until a player near it holds a gun.
class CDSGuardGroup
{
    eAIGroup CDSGroup;
    string CDSHostile;
    bool CDSAngry;
    bool CDSAlert;
    PlayerBase CDSLast;
    float CDSArmedFor;
    int CDSShown;
    vector CDSCentre;
    float CDSRadius;
    ref TStringArray CDSInside = new TStringArray;
}
#endif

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
    protected float m_CDSSteerWait;
    protected float m_CDSHordeLogWait;
    protected float m_CDSHordeSpeed = 1;
    protected ref array<ref CDSWalker> m_CDSWalkers = new array<ref CDSWalker>;
    protected ref array<Object> m_CDSHorde = new array<Object>;
    protected ref array<vector> m_CDSMarks = new array<vector>;
    // Survivor AI that ServerLab spawned through DayZ-Expansion-AI (only when it is installed).
    protected ref array<Object> m_CDSPeople = new array<Object>;
    // On: spawned AI keep their faction's gear but act as guards (only shoot players who raise a weapon or attack).
    protected bool m_CDSArmedOnly = true;
    protected float m_CDSGuardWait;
    // Seconds a player may hold a gun near guards before they open fire.
    protected float m_CDSGuardWarn = 60;
#ifdef EXPANSIONMODAI
    protected ref array<ref CDSGuardGroup> m_CDSGuardGroups = new array<ref CDSGuardGroup>;
#endif
    // Player names with godmode; checked every 10 s, so it survives a new character after death or a reconnect.
    protected ref TStringArray m_CDSGods = new TStringArray;
    protected ref TStringArray m_CDSAmmo = new TStringArray;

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
        ServerLabApi.RegisterCommand("horde_route");
        ServerLabApi.RegisterCommand("horde_ahead");
        ServerLabApi.RegisterCommand("roof");
        ServerLabApi.RegisterCommand("look");
        ServerLabApi.RegisterCommand("horde_target");
        ServerLabApi.RegisterCommand("horde_look");
        ServerLabApi.RegisterCommand("horde_forward");
        ServerLabApi.RegisterCommand("surface");
        ServerLabApi.RegisterCommand("horde_clear");
        ServerLabApi.RegisterCommand("horde_status");
        ServerLabApi.RegisterCommand("mark");
        ServerLabApi.RegisterCommand("mark_clear");
        ServerLabApi.RegisterCommand("horde_marks");
        ServerLabApi.RegisterCommand("horde_speed");
        ServerLabApi.RegisterCommand("spawn_look");
        ServerLabApi.RegisterCommand("build");
        ServerLabApi.RegisterCommand("camp");
        ServerLabApi.RegisterCommand("give");
        ServerLabApi.RegisterCommand("kit");
        ServerLabApi.RegisterCommand("hardcore");
        ServerLabApi.RegisterCommand("zombies");
        ServerLabApi.RegisterCommand("ai_spawn");
        ServerLabApi.RegisterCommand("ai_patrol");
        ServerLabApi.RegisterCommand("ai_clear");
        ServerLabApi.RegisterCommand("ai_status");
        ServerLabApi.RegisterCommand("ai_rule");
        ServerLabApi.RegisterCommand("nudge");
        ServerLabApi.RegisterCommand("godmode");
        ServerLabApi.RegisterCommand("convoy");
        ServerLabApi.RegisterCommand("ammo");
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

    // The road surface at a spot, or "" when there is no road there.
    protected string CDSRoadAt(float x, float z)
    {
        SurfaceDetectionParameters query = new SurfaceDetectionParameters;
        query.type = SurfaceDetectionType.Roadway;
        query.position = Vector(x, GetGame().SurfaceY(x, z) + 2, z);
        query.rsd = RoadSurfaceDetection.UNDER;
        SurfaceDetectionResult answer = new SurfaceDetectionResult;
        // Roads come back as a nameless object. The ground texture alone is not enough:
        // the verge beside a road is often gravel too.
        if (!GetGame().GetSurface(query, answer) || !answer.surface || !answer.object || House.Cast(answer.object))
            return "";
        string name = answer.surface.GetName();
        name.ToLower();
        TStringArray roads = {"asphalt", "gravel", "road", "concrete", "cobble", "tarmac"};
        foreach (string road : roads)
        {
            if (name.IndexOf(road) >= 0)
                return name;
        }
        return "";
    }

    // "PlayerName": what the ground and the road layer are where the player stands.
    protected string CDSSurface(string wanted)
    {
        Man man = CDSFindPlayer(wanted);
        if (!man)
            return "No single player named " + wanted + " on the server.";
        vector at = man.GetPosition();
        string ground;
        GetGame().SurfaceGetType(at[0], at[2], ground);
        SurfaceDetectionParameters query = new SurfaceDetectionParameters;
        query.type = SurfaceDetectionType.Roadway;
        query.position = Vector(at[0], GetGame().SurfaceY(at[0], at[2]) + 2, at[2]);
        query.rsd = RoadSurfaceDetection.UNDER;
        SurfaceDetectionResult answer = new SurfaceDetectionResult;
        string roadway = "none";
        if (GetGame().GetSurface(query, answer) && answer.surface)
            roadway = answer.surface.GetName();
        string objectName = "no object";
        if (answer.object)
            objectName = answer.object.GetType();
        bool isRoad = CDSRoadAt(at[0], at[2]) != "";
        string text = "Ground: " + ground + ". Roadway: " + roadway;
        text += " (" + objectName + "). Counts as road: " + isRoad.ToString() + ".";
        return text;
    }

    // A walkable route between the checkpoints from the game's navmesh, preferring roads.
    protected array<vector> CDSPath(array<vector> points)
    {
        PGFilter filter = new PGFilter;
        filter.SetFlags(PGPolyFlags.ALL, PGPolyFlags.DISABLED, PGPolyFlags.NONE);
        filter.SetCost(PGAreaType.ROADWAY, 1);
        filter.SetCost(PGAreaType.TERRAIN, 6);
        filter.SetCost(PGAreaType.TREE, 8);
        filter.SetCost(PGAreaType.OBJECTS, 8);
        AIWorld world = GetGame().GetWorld().GetAIWorld();
        array<vector> path = new array<vector>;
        for (int i = 0; i + 1 < points.Count(); i++)
        {
            vector from = points[i];
            vector to = points[i + 1];
            from[1] = GetGame().SurfaceY(from[0], from[2]);
            to[1] = GetGame().SurfaceY(to[0], to[2]);
            TVectorArray part = new TVectorArray;
            if (!world.FindPath(from, to, filter, part) || part.Count() < 2)
            {
                part.Clear();
                part.Insert(from);
                part.Insert(to);
            }
            for (int k = 0; k < part.Count(); k++)
            {
                if (path.Count() == 0 || k > 0)
                    path.Insert(part[k]);
            }
        }
        return path;
    }

    // Infected that walk a route together at walking speed; they attack as usual when they notice someone.
    protected string CDSRoute(int count, array<vector> points, bool road = false)
    {
        if (points.Count() < 2)
            return "A route needs at least two points.";
        if (road && CDSRoadAt(points[0][0], points[0][2]) == "")
            return "The spot you look at is not on a road. Look at the road itself.";
        array<vector> path = points;
        if (!road)
            path = CDSPath(points);
        TStringArray kinds = {"ZmbM_CitizenASkinny_Brown", "ZmbM_HermitSkinny_Beige", "ZmbF_CitizenANormal_Blue", "ZmbM_FarmerFat_Green", "ZmbF_JournalistNormal_White", "ZmbM_SoldierNormal"};
        int made = 0;
        for (int i = 0; i < count; i++)
        {
            vector spot = points[0] + Vector(Math.RandomFloat(-6, 6), 0, Math.RandomFloat(-6, 6));
            DayZInfected zombie = DayZInfected.Cast(CDSPlace(kinds.GetRandomElement(), spot));
            if (!zombie)
                continue;
            CDSWalker walker = new CDSWalker;
            walker.CDSZombie = zombie;
            walker.CDSPoints = path;
            walker.CDSNext = 1;
            walker.CDSLast = zombie.GetPosition();
            walker.CDSRoad = road;
            m_CDSWalkers.Insert(walker);
            m_CDSHorde.Insert(zombie);
            made++;
        }
        return made.ToString() + " infected walk a route of " + path.Count().ToString() + " path points.";
    }

    protected void CDSSteer()
    {
        for (int i = m_CDSWalkers.Count() - 1; i >= 0; i--)
        {
            CDSWalker walker = m_CDSWalkers[i];
            if (!walker.CDSZombie || !walker.CDSZombie.IsAlive())
            {
                m_CDSWalkers.Remove(i);
                continue;
            }
            DayZInfectedInputController input = walker.CDSZombie.GetInputController();
            if (!input)
                continue;
            // At the end of the route the game's own AI takes over for good.
            if (walker.CDSNext >= walker.CDSPoints.Count())
            {
                input.OverrideMovementSpeed(false, 0);
                input.OverrideHeading(false, 0);
                m_CDSWalkers.Remove(i);
                continue;
            }
            // Chasing or fighting someone: the game's AI leads; back on the route once it calms down.
            if (input.GetMindState() >= DayZInfectedConstants.MINDSTATE_CHASE)
            {
                input.OverrideMovementSpeed(false, 0);
                input.OverrideHeading(false, 0);
                walker.CDSStuck = 0;
                walker.CDSLast = walker.CDSZombie.GetPosition();
                continue;
            }
            vector here = walker.CDSZombie.GetPosition();
            // Stuck for four seconds: try the next point of the path.
            if (vector.Distance(here, walker.CDSLast) < 0.3)
                walker.CDSStuck += 0.5;
            else
                walker.CDSStuck = 0;
            walker.CDSLast = here;
            vector way = walker.CDSPoints[walker.CDSNext] - here;
            way[1] = 0;
            if (walker.CDSRoad && way.Length() >= 15)
            {
                // Follow the road: of the spots 10 m ahead that are on a road, the one closest to the goal's direction.
                float goal = way.VectorToAngles()[0];
                float bestTurn = 1000;
                bool bestMiddle = false;
                vector best = way;
                for (float turn = -75; turn <= 75; turn += 15)
                {
                    float angle = (goal + turn) * Math.DEG2RAD;
                    vector probe = here + Vector(Math.Sin(angle) * 10, 0, Math.Cos(angle) * 10);
                    if (CDSRoadAt(probe[0], probe[2]) == "")
                        continue;
                    // The middle of the road: also road 2.5 m to each side of the spot.
                    vector side = Vector(Math.Cos(angle) * 2.5, 0, -Math.Sin(angle) * 2.5);
                    vector left = probe + side;
                    vector right = probe - side;
                    bool middle = CDSRoadAt(left[0], left[2]) != "" && CDSRoadAt(right[0], right[2]) != "";
                    float size = Math.AbsFloat(turn);
                    if ((middle && !bestMiddle) || (middle == bestMiddle && size < bestTurn))
                    {
                        bestMiddle = middle;
                        bestTurn = size;
                        best = probe - here;
                    }
                }
                way = best;
                if (walker.CDSStuck >= 4)
                {
                    // Stuck on the road: let the game's AI free it for a moment.
                    input.OverrideMovementSpeed(false, 0);
                    input.OverrideHeading(false, 0);
                    walker.CDSStuck = 0;
                    continue;
                }
                input.OverrideMovementSpeed(true, m_CDSHordeSpeed);
                input.OverrideHeading(true, way.VectorToAngles()[0] * Math.DEG2RAD);
                continue;
            }
            if (way.Length() < 2.5 || (walker.CDSRoad && way.Length() < 15) || walker.CDSStuck >= 4)
            {
                walker.CDSNext++;
                walker.CDSStuck = 0;
                continue;
            }
            input.OverrideMovementSpeed(true, m_CDSHordeSpeed);
            input.OverrideHeading(true, way.VectorToAngles()[0] * Math.DEG2RAD);
        }
    }

    // Where a player looks: the first thing hit within 500 m.
    protected bool CDSLookPoint(PlayerBase player, out vector hit, out vector normal)
    {
        float pitch = 0;
        HumanCommandWeapons weapons = player.GetCommandModifier_Weapons();
        if (weapons)
            pitch = weapons.GetBaseAimingAngleUD() * Math.DEG2RAD;
        vector flat = player.GetDirection();
        flat[1] = 0;
        flat.Normalize();
        vector look = flat * Math.Cos(pitch) + Vector(0, Math.Sin(pitch), 0);
        vector eye = player.GetPosition() + Vector(0, 1.6, 0);
        int component;
        set<Object> found = new set<Object>;
        return DayZPhysics.RaycastRV(eye, eye + look * 500, hit, normal, component, found, null, player, false, false, ObjIntersectView);
    }

    // "PlayerName": to the first thing the player is looking at, up to 500 m away.
    protected string CDSLook(string wanted)
    {
        PlayerBase player = PlayerBase.Cast(CDSFindPlayer(wanted));
        if (!player)
            return "No single player named " + wanted + " on the server.";
        if (player.GetParent())
            return player.GetIdentity().GetName() + " is in a vehicle; ask them to get out first.";
        vector hit, normal;
        if (!CDSLookPoint(player, hit, normal))
            return "Nothing in sight within 500 m.";
        vector spot = hit;
        if (normal[1] < 0.5)
        {
            vector back = player.GetDirection();
            back[1] = 0;
            back.Normalize();
            spot = hit - back * 0.6;  // a wall: stand just in front of it
        }
        float distance = vector.Distance(player.GetPosition(), hit);
        spot[1] = spot[1] + 0.3;
        player.SetPosition(spot);
        return player.GetIdentity().GetName() + " moved " + Math.Round(distance).ToString() + " m to where they looked.";
    }

    // "count PlayerName": infected appear where the player looks and walk to the player along the roads.
    protected string CDSHordeLook(string argument)
    {
        string first, wanted;
        if (!CDSSplit(argument, first, wanted))
            return "Give a count and a player name.";
        PlayerBase player = PlayerBase.Cast(CDSFindPlayer(wanted));
        if (!player)
            return "No single player named " + wanted + " on the server.";
        vector hit, normal;
        if (!CDSLookPoint(player, hit, normal))
            return "Nothing in sight within 500 m.";
        array<vector> points = new array<vector>;
        points.Insert(hit);
        points.Insert(player.GetPosition());
        return CDSRoute(Math.Clamp(first.ToInt(), 1, 250), points);
    }

    // "count metres PlayerName": infected appear where the player looks and walk on along the roads,
    // that many metres further in the direction the player looks.
    protected string CDSHordeForward(string argument)
    {
        string first, rest, second, wanted;
        if (!CDSSplit(argument, first, rest) || !CDSSplit(rest, second, wanted))
            return "Give a count, metres and a player name.";
        PlayerBase player = PlayerBase.Cast(CDSFindPlayer(wanted));
        if (!player)
            return "No single player named " + wanted + " on the server.";
        vector hit, normal;
        if (!CDSLookPoint(player, hit, normal))
            return "Nothing in sight within 500 m.";
        vector ahead = player.GetDirection();
        ahead[1] = 0;
        ahead.Normalize();
        float metres = Math.Clamp(second.ToFloat(), 20, 3000);
        array<vector> points = new array<vector>;
        // Never into the sea or a pond: pull the goal back towards land.
        vector goal = hit + ahead * metres;
        while (metres > 20 && (GetGame().SurfaceIsSea(goal[0], goal[2]) || GetGame().SurfaceIsPond(goal[0], goal[2])))
        {
            metres -= 25;
            goal = hit + ahead * metres;
        }
        points.Insert(hit);
        points.Insert(goal);
        return CDSRoute(Math.Clamp(first.ToInt(), 1, 250), points, true);
    }

    // Where the walking infected are: their middle, how many are on a road, chasing, and where they go.
    protected string CDSHordeStatus()
    {
        int alive = 0;
        foreach (Object thing : m_CDSHorde)
        {
            if (thing && EntityAI.Cast(thing) && EntityAI.Cast(thing).IsAlive())
                alive++;
        }
        if (m_CDSWalkers.Count() == 0)
            return alive.ToString() + " spawned infected alive, none walking a route.";
        vector middle = "0 0 0";
        int onRoad = 0;
        int chasing = 0;
        foreach (CDSWalker walker : m_CDSWalkers)
        {
            if (!walker.CDSZombie)
                continue;
            vector here = walker.CDSZombie.GetPosition();
            middle = middle + here;
            if (CDSRoadAt(here[0], here[2]) != "")
                onRoad++;
            DayZInfectedInputController input = walker.CDSZombie.GetInputController();
            if (input && input.GetMindState() >= DayZInfectedConstants.MINDSTATE_CHASE)
                chasing++;
        }
        middle = middle * (1.0 / m_CDSWalkers.Count());
        CDSWalker one = m_CDSWalkers[0];
        vector goal = one.CDSPoints[Math.Min(one.CDSNext, one.CDSPoints.Count() - 1)];
        string text = m_CDSWalkers.Count().ToString() + " walking (" + alive.ToString() + " alive)";
        text += ", middle at " + Math.Round(middle[0]).ToString() + ", " + Math.Round(middle[2]).ToString();
        text += "; " + onRoad.ToString() + " on a road, " + chasing.ToString() + " chasing";
        text += "; heading for " + Math.Round(goal[0]).ToString() + ", " + Math.Round(goal[2]).ToString();
        float away = vector.Distance(middle, goal);
        text += ", " + Math.Round(away).ToString() + " m away.";
        return text;
    }

    // "PlayerName": remembers the spot the player looks at as the next checkpoint (at most 10).
    protected string CDSMark(string wanted)
    {
        PlayerBase player = PlayerBase.Cast(CDSFindPlayer(wanted));
        if (!player)
            return "No single player named " + wanted + " on the server.";
        vector hit, normal;
        if (!CDSLookPoint(player, hit, normal))
            return "Nothing in sight within 500 m. Look a little down at the ground.";
        if (m_CDSMarks.Count() >= 10)
            return "Already 10 checkpoints. Send the horde or clear them first.";
        m_CDSMarks.Insert(hit);
        string road = "on a road";
        if (CDSRoadAt(hit[0], hit[2]) == "")
            road = "not on a road";
        string text = "Checkpoint " + m_CDSMarks.Count().ToString();
        text += " at " + Math.Round(hit[0]).ToString() + ", " + Math.Round(hit[2]).ToString() + " (" + road + ").";
        return text;
    }

    // "count [road|straight]": infected appear at the first checkpoint and walk the checkpoints in order,
    // keeping to the roads between them (road, the default) or going straight from one to the next.
    protected string CDSHordeMarks(string argument)
    {
        if (m_CDSMarks.Count() < 2)
            return "Mark at least two checkpoints first.";
        string first, mode;
        if (!CDSSplit(argument, first, mode))
        {
            first = argument;
            mode = "road";
        }
        mode.ToLower();
        array<vector> points = new array<vector>;
        points.Copy(m_CDSMarks);
        string answer = CDSRoute(Math.Clamp(first.ToInt(), 1, 250), points, mode != "straight");
        m_CDSMarks.Clear();
        return answer;
    }

    // "walk", "jog" or "sprint": how fast every route horde moves, now and from now on.
    protected string CDSHordeSpeed(string argument)
    {
        argument.TrimInPlace();
        argument.ToLower();
        if (argument == "walk")
            m_CDSHordeSpeed = 1;
        else if (argument == "jog")
            m_CDSHordeSpeed = 2;
        else if (argument == "sprint")
            m_CDSHordeSpeed = 3;
        else
            return "Give walk, jog or sprint.";
        return "Route hordes now " + argument + ".";
    }

    // "count spread ClassName PlayerName": that many where the player looks, spread over a circle of
    // that many metres. Removed again by horde_clear.
    protected string CDSSpawnLook(string argument)
    {
        string first, rest, second, more, type, wanted;
        if (!CDSSplit(argument, first, rest) || !CDSSplit(rest, second, more) || !CDSSplit(more, type, wanted))
            return "Give a count, a spread in metres, a class name and a player name.";
        if (!GetGame().ConfigIsExisting("CfgVehicles " + type))
            return "No item called " + type + ".";
        PlayerBase player = PlayerBase.Cast(CDSFindPlayer(wanted));
        if (!player)
            return "No single player named " + wanted + " on the server.";
        vector hit, normal;
        if (!CDSLookPoint(player, hit, normal))
            return "Nothing in sight within 500 m. Look a little down at the ground.";
        int count = Math.Clamp(first.ToInt(), 1, 50);
        float spread = Math.Clamp(second.ToFloat(), 0, 50);
        int made = 0;
        for (int i = 0; i < count; i++)
        {
            float angle = Math.RandomFloat(0, Math.PI2);
            float distance = Math.RandomFloat(0, spread);
            Object thing = CDSPlace(type, hit + Vector(Math.Cos(angle) * distance, 0, Math.Sin(angle) * distance));
            if (!thing)
                continue;
            m_CDSHorde.Insert(thing);
            made++;
        }
        float away = vector.Distance(player.GetPosition(), hit);
        string text = made.ToString() + " " + type + " placed " + Math.Round(away).ToString() + " m away";
        text += ", within " + Math.Round(spread).ToString() + " m.";
        return text;
    }

    // Puts one item in the player's inventory, or at their feet when there is no room.
    protected bool CDSGiveTo(PlayerBase player, string type)
    {
        if (player.GetInventory().CreateInInventory(type))
            return true;
        vector feet = player.GetPosition();
        return GetGame().CreateObjectEx(type, feet, ECE_PLACE_ON_SURFACE) != null;
    }

    // "ClassName PlayerName": one item straight into the player's inventory.
    protected string CDSGive(string argument)
    {
        string type, wanted;
        if (!CDSSplit(argument, type, wanted))
            return "Give a class name and a player name.";
        if (!GetGame().ConfigIsExisting("CfgVehicles " + type) && !GetGame().ConfigIsExisting("CfgWeapons " + type) && !GetGame().ConfigIsExisting("CfgMagazines " + type))
            return "No item called " + type + ".";
        PlayerBase player = PlayerBase.Cast(CDSFindPlayer(wanted));
        if (!player)
            return "No single player named " + wanted + " on the server.";
        if (!CDSGiveTo(player, type))
            return "The game could not create " + type + ".";
        return type + " given to " + player.GetIdentity().GetName() + ".";
    }

    // "m4|ak|sniper PlayerName": a weapon in the hands with magazines, ammo and a vest.
    protected string CDSKit(string argument)
    {
        string style, wanted;
        if (!CDSSplit(argument, style, wanted))
            return "Give a kit (m4, ak, sniper) and a player name.";
        style.ToLower();
        PlayerBase player = PlayerBase.Cast(CDSFindPlayer(wanted));
        if (!player)
            return "No single player named " + wanted + " on the server.";
        string gun;
        TStringArray items;
        TStringArray parts;
        if (style == "m4")
        {
            gun = "M4A1";
            parts = {"M4_CQBBttstck", "M4_RISHndgrd", "ACOGOptic", "M4_Suppressor", "UniversalLight", "M9A1_Bayonet"};
            items = {"Mag_STANAG_30Rnd", "Mag_STANAG_30Rnd", "Mag_STANAG_30Rnd", "AmmoBox_556x45_20Rnd", "PlateCarrierVest"};
        }
        else if (style == "ak")
        {
            gun = "AKM";
            parts = {"AK_PlasticBttstck", "AK_RailHndgrd", "KobraOptic", "AK_Suppressor", "UniversalLight", "AK_Bayonet"};
            items = {"Mag_AKM_30Rnd", "Mag_AKM_30Rnd", "Mag_AKM_30Rnd", "AmmoBox_762x39_20Rnd", "PlateCarrierVest"};
        }
        else if (style == "sniper")
        {
            gun = "Mosin9130";
            parts = {"PUScopeOptic", "Mosin_Bayonet"};
            items = {"Ammo_762x54", "Ammo_762x54", "GhillieSuit_Woodland"};
        }
        else
            return "Unknown kit. Use m4, ak or sniper.";
        int given = 0;
        // The vest first, so the magazines have room.
        for (int i = items.Count() - 1; i >= 0; i--)
        {
            if (CDSGiveTo(player, items[i]))
                given++;
        }
        EntityAI weapon = player.GetHumanInventory().GetEntityInHands();
        if (!weapon)
            weapon = player.GetHumanInventory().CreateInHands(gun);
        else
            weapon = player.GetInventory().CreateInInventory(gun);
        if (!weapon)
        {
            CDSGiveTo(player, gun);
            return gun + " (no room in the hands) and " + given.ToString() + " items given.";
        }
        // A complete weapon: every part on, and a battery in the light.
        int fitted = 0;
        foreach (string part : parts)
        {
            EntityAI piece = weapon.GetInventory().CreateAttachment(part);
            if (!piece)
                continue;
            fitted++;
            if (part == "UniversalLight")
                piece.GetInventory().CreateAttachment("Battery9V");
        }
        string text = gun + " with " + fitted.ToString() + " of " + parts.Count().ToString() + " parts";
        text += ", and " + given.ToString() + " items given.";
        return text;
    }

    // "on" or "off": only head shots kill infected, leg hits make them crawl.
    // New infected follow the switch; those already within 1 km of a player are switched now.
    protected string CDSHardcoreSwitch(string argument)
    {
        argument.TrimInPlace();
        argument.ToLower();
        if (argument != "on" && argument != "off")
            return "Give on or off.";
        CDSHardcore.SetHardcore(argument == "on");
        return "Hardcore " + argument + " (" + CDSApplyRules().ToString() + " infected near players switched).";
    }

    // Applies the infected rules to every living infected within 1 km of a player.
    protected int CDSApplyRules()
    {
        array<Man> players = new array<Man>;
        GetGame().GetPlayers(players);
        int changed = 0;
        foreach (Man man : players)
        {
            array<Object> near = new array<Object>;
            GetGame().GetObjectsAtPosition(man.GetPosition(), 1000, near, null);
            foreach (Object thing : near)
            {
                ZombieBase zombie = ZombieBase.Cast(thing);
                if (!zombie || !zombie.IsAlive())
                    continue;
                CDSHardcore.Apply(zombie);
                changed++;
            }
        }
        return changed;
    }

    // "setting value" for every infected on the server, or "show":
    // melee head|any, guns head|any, crawl on|off, speed free|walk|jog|sprint, climb on|off,
    // strength 0-3, toughness 0.2-10, chase seconds (0 = no limit), reset.
    protected string CDSZombieRules(string argument)
    {
        string setting, value;
        argument.TrimInPlace();
        if (!CDSSplit(argument, setting, value))
            setting = argument;
        setting.ToLower();
        value.TrimInPlace();
        value.ToLower();
        if (setting == "show" || setting == "")
            return "Infected: " + CDSHardcore.Describe() + ".";
        if (setting == "melee" && (value == "head" || value == "any"))
            CDSHardcore.KillMelee = value;
        else if ((setting == "guns" || setting == "gun") && (value == "head" || value == "any"))
            CDSHardcore.KillGun = value;
        else if (setting == "crawl" && (value == "on" || value == "off"))
            CDSHardcore.LegCrawl = value == "on";
        else if (setting == "climb" && (value == "on" || value == "off"))
            CDSHardcore.Climb = value == "on";
        else if (setting == "speed" && (value == "free" || value == "walk" || value == "jog" || value == "sprint"))
        {
            TStringArray speeds = {"free", "walk", "jog", "sprint"};
            CDSHardcore.SpeedCap = speeds.Find(value);
        }
        else if (setting == "strength")
            CDSHardcore.Strength = Math.Clamp(value.ToFloat(), 0, 3);
        else if (setting == "toughness")
            CDSHardcore.Toughness = Math.Clamp(value.ToFloat(), 0.2, 10);
        else if (setting == "chase")
            CDSHardcore.ChaseTime = Math.Clamp(value.ToFloat(), 0, 600);
        else if (setting == "reset")
        {
            CDSHardcore.SetHardcore(false);
            CDSHardcore.LegCrawl = true;
            CDSHardcore.SpeedCap = 0;
            CDSHardcore.Climb = true;
            CDSHardcore.Strength = 1;
            CDSHardcore.Toughness = 1;
            CDSHardcore.ChaseTime = 0;
        }
        else
            return "Unknown. Use melee, guns, crawl, speed, climb, strength, toughness, chase, reset or show.";
        int changed = CDSApplyRules();
        return "Infected now: " + CDSHardcore.Describe() + " (" + changed.ToString() + " near players).";
    }

    // Faction names people use, turned into Expansion AI faction names.
    protected string CDSFactionName(string wanted)
    {
        wanted.ToLower();
        if (wanted == "bandit" || wanted == "bandits" || wanted == "raiders")
            return "Raiders";
        if (wanted == "soldier" || wanted == "soldiers" || wanted == "military" || wanted == "west")
            return "West";
        if (wanted == "east" || wanted == "russian")
            return "East";
        if (wanted == "guard" || wanted == "guards")
            return "Guards";
        if (wanted == "mercenary" || wanted == "mercenaries")
            return "Mercenaries";
        if (wanted == "civilian" || wanted == "civilians" || wanted == "survivor")
            return "Civilian";
        if (wanted == "passive")
            return "Passive";
        return "";
    }

#ifdef EXPANSIONMODAI
    // Spawns a group of Expansion AI around a spot. how: "halt" stays, "loop", "alternate" or "once" walks the route.
    protected int CDSPeopleAt(vector centre, int count, string factionName, float near, float far, string how, array<vector> route = null)
    {
        eAIFaction faction = eAIFaction.Create(factionName);
        if (!faction)
            return 0;
        string loadout = faction.GetDefaultLoadout();
        bool watched = m_CDSArmedOnly;
        if (watched)
            faction = eAIFaction.Create("Guards");
        eAIGroup group;
        int made = 0;
        for (int i = 0; i < count; i++)
        {
            float angle = Math.RandomFloat(0, Math.PI2);
            float distance = Math.RandomFloat(near, far);
            vector spot = centre + Vector(Math.Cos(angle) * distance, 0, Math.Sin(angle) * distance);
            spot[1] = GetGame().SurfaceY(spot[0], spot[2]);
            eAIBase person = eAIBase.Cast(GetGame().CreateObject(eAISurvivor.GetQuasiRandom(), spot));
            if (!person)
                continue;
            ExpansionHumanLoadout.Apply(person, loadout, true);
            if (!group)
            {
                group = person.GetGroup();
                group.SetFaction(faction);
            }
            else
                person.SetGroup(group);
            m_CDSPeople.Insert(person);
            made++;
        }
        if (!group)
            return 0;
        if (watched)
        {
            CDSGuardGroup guard = new CDSGuardGroup;
            guard.CDSGroup = group;
            guard.CDSHostile = factionName;
            guard.CDSCentre = centre;
            guard.CDSRadius = Math.Max(far + 6, 20);
            m_CDSGuardGroups.Insert(guard);
        }
        group.ClearWaypoints();
        if (route)
        {
            foreach (vector point : route)
                group.AddWaypoint(point);
        }
        if (how == "loop")
            group.SetWaypointBehaviour(eAIWaypointBehavior.LOOP);
        else if (how == "alternate")
            group.SetWaypointBehaviour(eAIWaypointBehavior.ALTERNATE);
        else if (how == "once")
            group.SetWaypointBehaviour(eAIWaypointBehavior.ONCE);
        else
            group.SetWaypointBehaviour(eAIWaypointBehavior.HALT);
        return made;
    }
#endif

    // "count faction PlayerName": armed survivors where the player looks (needs DayZ-Expansion-AI).
    protected string CDSAISpawn(string argument)
    {
#ifdef EXPANSIONMODAI
        string first, rest, kind, wanted;
        if (!CDSSplit(argument, first, rest) || !CDSSplit(rest, kind, wanted))
            return "Give a count, a faction (bandit, soldier, east, guard, mercenary, civilian, passive) and a player name.";
        string factionName = CDSFactionName(kind);
        if (factionName == "")
            return "Unknown faction " + kind + ". Use bandit, soldier, east, guard, mercenary, civilian or passive.";
        PlayerBase player = PlayerBase.Cast(CDSFindPlayer(wanted));
        if (!player)
            return "No single player named " + wanted + " on the server.";
        vector hit, normal;
        if (!CDSLookPoint(player, hit, normal))
            return "Nothing in sight within 500 m. Look a little down at the ground.";
        int count = Math.Clamp(first.ToInt(), 1, 10);
        int made = CDSPeopleAt(hit, count, factionName, 0, 5, "halt");
        float away = vector.Distance(player.GetPosition(), hit);
        return made.ToString() + " " + factionName + " AI placed " + Math.Round(away).ToString() + " m away.";
#else
        return "DayZ-Expansion-AI is not installed on this server.";
#endif
    }

    // "count faction loop|alternate|once": a group that walks the checkpoints set with mark.
    protected string CDSAIPatrol(string argument)
    {
#ifdef EXPANSIONMODAI
        string first, rest, kind, how;
        if (!CDSSplit(argument, first, rest))
            return "Give a count, a faction and loop, alternate or once.";
        if (!CDSSplit(rest, kind, how))
        {
            kind = rest;
            how = "loop";
        }
        how.TrimInPlace();
        how.ToLower();
        if (how != "loop" && how != "alternate" && how != "once")
            return "Give loop, alternate or once.";
        string factionName = CDSFactionName(kind);
        if (factionName == "")
            return "Unknown faction " + kind + ". Use bandit, soldier, east, guard, mercenary, civilian or passive.";
        if (m_CDSMarks.Count() < 2)
            return "Set at least 2 checkpoints with mark first.";
        array<vector> route = new array<vector>;
        route.Copy(m_CDSMarks);
        int count = Math.Clamp(first.ToInt(), 1, 10);
        int made = CDSPeopleAt(route[0], count, factionName, 0, 4, how, route);
        m_CDSMarks.Clear();
        string text = made.ToString() + " " + factionName + " AI patrol " + route.Count().ToString();
        text += " checkpoints (" + how + ").";
        return text;
#else
        return "DayZ-Expansion-AI is not installed on this server.";
#endif
    }

    // "armed": spawned AI only shoot players who raise a weapon or attack. "all": their faction decides.
    protected string CDSAIRule(string argument)
    {
        argument.TrimInPlace();
        argument.ToLower();
        string first, rest;
        if (CDSSplit(argument, first, rest) && first == "warn")
        {
            m_CDSGuardWarn = Math.Clamp(rest.ToFloat(), 0, 120);
            return "Guards fire after " + Math.Round(m_CDSGuardWarn).ToString() + " s with a gun in hand.";
        }
        if (argument == "armed")
            m_CDSArmedOnly = true;
        else if (argument == "all")
            m_CDSArmedOnly = false;
        else if (argument != "" && argument != "show")
            return "Give armed or all.";
        if (m_CDSArmedOnly)
            return "New AI aim at players within 150 m who hold a gun, and fire after " + Math.Round(m_CDSGuardWarn).ToString() + " s.";
        return "New AI follow their faction and may shoot anyone.";
    }

    // "metres PlayerName": moves the player that far the way they face (negative = backwards).
    protected string CDSNudge(string argument)
    {
        string first, wanted;
        if (!CDSSplit(argument, first, wanted))
            return "Give metres and a player name.";
        PlayerBase player = PlayerBase.Cast(CDSFindPlayer(wanted));
        if (!player)
            return "No single player named " + wanted + " on the server.";
        if (player.GetParent())
            return player.GetIdentity().GetName() + " is in a vehicle; ask them to get out first.";
        float metres = Math.Clamp(first.ToFloat(), -200, 200);
        vector facing = player.GetDirection();
        facing[1] = 0;
        facing.Normalize();
        vector spot = player.GetPosition() + facing * metres;
        spot[1] = GetGame().SurfaceY(spot[0], spot[2]);
        player.SetPosition(spot);
        return player.GetIdentity().GetName() + " moved " + Math.Round(metres).ToString() + " m.";
    }

    // "on|off PlayerName": the player takes no damage at all.
    protected string CDSGodmode(string argument)
    {
        string state, wanted;
        if (!CDSSplit(argument, state, wanted))
            return "Give on or off and a player name.";
        state.ToLower();
        if (state != "on" && state != "off")
            return "Give on or off.";
        PlayerBase player = PlayerBase.Cast(CDSFindPlayer(wanted));
        if (!player)
            return "No single player named " + wanted + " on the server.";
        string name = player.GetIdentity().GetName();
        int at = m_CDSGods.Find(name);
        if (state == "on" && at < 0)
            m_CDSGods.Insert(name);
        if (state == "off" && at >= 0)
            m_CDSGods.Remove(at);
        player.SetAllowDamage(state == "off");
        return "Godmode " + state + " for " + name + ".";
    }

    // "on|off PlayerName": the magazine in the player's gun is topped up four times a second.
    protected string CDSUnlimitedAmmo(string argument)
    {
        string state, wanted;
        if (!CDSSplit(argument, state, wanted))
            return "Give on or off and a player name.";
        state.ToLower();
        if (state != "on" && state != "off")
            return "Give on or off.";
        PlayerBase player = PlayerBase.Cast(CDSFindPlayer(wanted));
        if (!player)
            return "No single player named " + wanted + " on the server.";
        string name = player.GetIdentity().GetName();
        int at = m_CDSAmmo.Find(name);
        if (state == "on" && at < 0)
            m_CDSAmmo.Insert(name);
        if (state == "off" && at >= 0)
            m_CDSAmmo.Remove(at);
        return "Unlimited ammo " + state + " for " + name + ".";
    }

    protected void CDSKeepAmmo()
    {
        if (m_CDSAmmo.Count() == 0)
            return;
        array<Man> players = new array<Man>;
        GetGame().GetPlayers(players);
        foreach (Man man : players)
        {
            if (!man.GetIdentity() || m_CDSAmmo.Find(man.GetIdentity().GetName()) < 0)
                continue;
            Weapon_Base gun = Weapon_Base.Cast(man.GetHumanInventory().GetEntityInHands());
            if (!gun)
                continue;
            for (int muzzle = 0; muzzle < gun.GetMuzzleCount(); muzzle++)
            {
                Magazine mag = gun.GetMagazine(muzzle);
                if (mag && mag.GetAmmoCount() < mag.GetAmmoMax())
                    mag.ServerSetAmmoCount(mag.GetAmmoMax());
            }
        }
    }

    protected void CDSKeepGods()
    {
        if (m_CDSGods.Count() == 0)
            return;
        array<Man> players = new array<Man>;
        GetGame().GetPlayers(players);
        foreach (Man man : players)
        {
            if (man.GetIdentity() && m_CDSGods.Find(man.GetIdentity().GetName()) >= 0 && man.GetAllowDamage())
                man.SetAllowDamage(false);
        }
    }

    // Four times a second: a player within 150 m holding a gun puts the group on alert (weapons up,
    // aiming at them). Still holding it after the warning time, the group opens fire; holstering calms it.
    protected void CDSWatchGuards(float step)
    {
#ifdef EXPANSIONMODAI
        if (m_CDSGuardGroups.Count() == 0)
            return;
        array<Man> players = new array<Man>;
        GetGame().GetPlayers(players);
        for (int i = m_CDSGuardGroups.Count() - 1; i >= 0; i--)
        {
            CDSGuardGroup guard = m_CDSGuardGroups[i];
            if (!guard.CDSGroup || guard.CDSGroup.Count() == 0)
            {
                m_CDSGuardGroups.Remove(i);
                continue;
            }
            Object first = guard.CDSGroup.GetMember(0);
            if (!first)
                continue;
            CDSAnnounceEntry(guard, players);
            PlayerBase target = null;
            float nearest = 150;
            foreach (Man man : players)
            {
                PlayerBase player = PlayerBase.Cast(man);
                if (!player || !player.IsAlive() || !player.GetIdentity())
                    continue;
                float distance = vector.Distance(player.GetPosition(), first.GetPosition());
                if (distance > nearest || !Weapon_Base.Cast(player.GetHumanInventory().GetEntityInHands()))
                    continue;
                nearest = distance;
                target = player;
                guard.CDSLast = player;
            }
            if (!target)
            {
                guard.CDSArmedFor = 0;
                if (guard.CDSAlert || guard.CDSAngry)
                    CDSCalmGuards(guard);
                continue;
            }
            if (!guard.CDSAlert)
            {
                guard.CDSAlert = true;
                guard.CDSShown = -1;
                CDSShout(target, "Drop your weapon!|Weapon down, now!|Lower it! Lower it!|Hands off that gun!");
            }
            guard.CDSArmedFor += step;
            // A countdown on screen, once a second, as long as the gun stays in the hands.
            int left = Math.Ceil(m_CDSGuardWarn - guard.CDSArmedFor);
            // Every 10 s at first, then every second for the last 10.
            bool due = guard.CDSShown < 0 || left <= 10 || left % 10 == 0;
            if (left > 0 && left != guard.CDSShown && due)
            {
                guard.CDSShown = left;
                string warning = "Senk våpenet: " + left.ToString() + " s";
                NotificationSystem.SendNotificationToPlayerIdentityExtended(target.GetIdentity(), 1.2, "Vaktene sikter på deg", warning);
                if (left == 30)
                    CDSShout(target, "I said drop it!|Don't make us do this.|We are not asking twice.");
                else if (left == 10)
                    CDSShout(target, "Last warning!|Ten seconds!|Final warning, put it away!");
            }
            if (guard.CDSArmedFor >= m_CDSGuardWarn && !guard.CDSAngry)
            {
                guard.CDSAngry = true;
                guard.CDSGroup.SetFaction(eAIFaction.Create(guard.CDSHostile));
                NotificationSystem.SendNotificationToPlayerIdentityExtended(target.GetIdentity(), 5, "Vaktene", "De åpner ild.");
                CDSShout(target, "Open fire!|Light him up!|Contact! Take him down!");
            }
            if (guard.CDSAngry)
                continue;
            vector aim = target.GetPosition() + Vector(0, 1.5, 0);
            for (int m = 0; m < guard.CDSGroup.Count(); m++)
            {
                eAIBase person = eAIBase.Cast(guard.CDSGroup.GetMember(m));
                if (!person || !person.IsAlive())
                    continue;
                person.RaiseWeapon(true);
                person.LookAtPosition(aim);
                person.AimAtPosition(aim);
            }
        }
#endif
    }

#ifdef EXPANSIONMODAI
    // A message when a player walks into the guarded camp, and again only after they have left it.
    protected void CDSAnnounceEntry(CDSGuardGroup guard, array<Man> players)
    {
        if (guard.CDSRadius <= 0)
            return;
        foreach (Man man : players)
        {
            if (!man.GetIdentity() || !man.IsAlive())
                continue;
            string id = man.GetIdentity().GetId();
            bool inside = vector.Distance(man.GetPosition(), guard.CDSCentre) <= guard.CDSRadius;
            int at = guard.CDSInside.Find(id);
            if (inside && at < 0)
            {
                guard.CDSInside.Insert(id);
                CDSShout(PlayerBase.Cast(man), "Halt! This is a guarded camp.|Easy now. Keep your weapon down in here.|Stay calm, stranger. Guns stay holstered.");
                string text = "Bevoktet område. Hold våpenet nede, ellers åpner vaktene ild etter ";
                text += Math.Round(m_CDSGuardWarn).ToString() + " s.";
                NotificationSystem.SendNotificationToPlayerIdentityExtended(man.GetIdentity(), 6, "Du går inn i en leir", text);
            }
            else if (!inside && at >= 0)
                guard.CDSInside.Remove(at);
        }
    }

    // A guard's line on the player's screen; lines are | separated and one is picked at random.
    protected void CDSShout(PlayerBase player, string lines)
    {
        if (!player || !player.GetIdentity())
            return;
        TStringArray pick = new TStringArray;
        lines.Split("|", pick);
        string line = pick.GetRandomElement();
        NotificationSystem.SendNotificationToPlayerIdentityExtended(player.GetIdentity(), 3, "Guard", "\"" + line + "\"");
    }

    protected void CDSCalmGuards(CDSGuardGroup guard)
    {
        if (guard.CDSAlert && guard.CDSLast)
            CDSShout(guard.CDSLast, "Good. Keep it that way.|Smart choice.|That's better.");
        if (guard.CDSAngry)
            guard.CDSGroup.SetFaction(eAIFaction.Create("Guards"));
        guard.CDSAngry = false;
        guard.CDSAlert = false;
        for (int m = 0; m < guard.CDSGroup.Count(); m++)
        {
            eAIBase person = eAIBase.Cast(guard.CDSGroup.GetMember(m));
            if (person && person.IsAlive())
                person.RaiseWeapon(false);
        }
    }
#endif

    protected string CDSAIClear()
    {
        int removed = 0;
        foreach (Object person : m_CDSPeople)
        {
            if (!person)
                continue;
            GetGame().ObjectDelete(person);
            removed++;
        }
        m_CDSPeople.Clear();
        return removed.ToString() + " AI removed.";
    }

    protected string CDSAIStatus()
    {
#ifdef EXPANSIONMODAI
        int alive = 0;
        foreach (Object person : m_CDSPeople)
        {
            EntityAI living = EntityAI.Cast(person);
            if (living && living.IsAlive())
                alive++;
        }
        return alive.ToString() + " of " + m_CDSPeople.Count().ToString() + " spawned AI alive.";
#else
        return "DayZ-Expansion-AI is not installed on this server.";
#endif
    }

    // One camp piece: x to the right and z forward of the centre (metres), turned with the camp.
    protected Object CDSPiece(string type, vector centre, float yaw, float x, float z, float turn)
    {
        float a = yaw * Math.DEG2RAD;
        vector spot = centre + Vector(x * Math.Cos(a) + z * Math.Sin(a), 0, z * Math.Cos(a) - x * Math.Sin(a));
        spot[1] = GetGame().SurfaceY(spot[0], spot[2]);
        int flags = ECE_PLACE_ON_SURFACE;
        bool solid = type.IndexOf("Land_") == 0 || type.IndexOf("StaticObj_") == 0 || type.IndexOf("Wreck_") == 0;
        if (solid)
            flags = ECE_SETUP | ECE_UPDATEPATHGRAPH | ECE_CREATEPHYSICS | ECE_NOLIFETIME;
        else if (GetGame().IsKindOf(type, "DZ_LightAI"))
            flags = ECE_PLACE_ON_SURFACE | ECE_INITAI | ECE_EQUIP_ATTACHMENTS;
        Object thing = GetGame().CreateObjectEx(type, spot, flags);
        if (!thing)
            return null;
        thing.SetOrientation(Vector(yaw + turn, 0, 0));
        if (solid)
            CDSSitOnGround(thing, Vector(yaw + turn, 0, 0));
        TentBase tent = TentBase.Cast(thing);
        if (tent)
            tent.Pitch(true);
        m_CDSHorde.Insert(thing);
        return thing;
    }

    // Let the engine put the building on the ground by its own land-contact points, the way the
    // map's buildings stand (foundations stay buried); then turn it upright to the camp's heading.
    protected void CDSSitOnGround(Object thing, vector heading)
    {
        thing.PlaceOnSurface();
        thing.SetOrientation(heading);
    }

    // Sends a Moving AI Convoy on one of its routes (empty = a random enabled route) while the
    // server runs. The optional CDSConvoyBridge mod makes the call, so this mod never needs the
    // convoy mod itself.
    protected string CDSConvoy(string route)
    {
        route.TrimInPlace();
        typename bridgeType = String("CDSConvoyBridge").ToType();
        if (!bridgeType)
            return "The convoy bridge is not loaded. Add @CDSConvoyBridge and Moving AI Convoy to the server.";
        Class bridge = bridgeType.Spawn();
        bool started;
        GetGame().GameScript.CallFunction(bridge, "CDSGo", started, route);
        string name = route;
        if (name == "")
            name = "a random route";
        if (started)
            return "Convoy started on " + name + ".";
        return "No convoy started on " + name + ". The route name may be wrong, it may already run, or all convoy slots are busy.";
    }

    protected void CDSFill(Object holder, TStringArray items)
    {
        EntityAI chest = EntityAI.Cast(holder);
        if (!chest)
            return;
        foreach (string item : items)
            chest.GetInventory().CreateInInventory(item);
    }

    protected int CDSGuards(vector centre, int count, TStringArray kinds, float near = 12, float far = 22, string faction = "")
    {
#ifdef EXPANSIONMODAI
        // With Expansion AI installed, a camp gets armed survivors of that faction as guards.
        if (faction != "")
            return CDSPeopleAt(centre, count, faction, near, far, "halt");
#endif
        int made = 0;
        for (int i = 0; i < count; i++)
        {
            float angle = Math.RandomFloat(0, Math.PI2);
            float distance = Math.RandomFloat(near, far);
            vector spot = centre + Vector(Math.Cos(angle) * distance, 0, Math.Sin(angle) * distance);
            Object guard = CDSPlace(kinds.GetRandomElement(), spot);
            if (!guard)
                continue;
            m_CDSHorde.Insert(guard);
            made++;
        }
        return made;
    }

    // A large military camp, 40 x 40 m, walled in with a gate towards the player.
    protected string CDSFort(vector hit, float yaw, int guards, TStringArray soldiers, TStringArray armyLoot, TStringArray medicine)
    {
        int made = 0;
        int walls = 0;
        // Walls every 4 m; the front side (towards the player) keeps an 8 m gate in the middle.
        for (float along = -18; along <= 18; along += 4)
        {
            bool gate = along > -4 && along < 4;
            if (!gate && CDSPiece("StaticObj_Wall_MilCnc_4", hit, yaw, along, -20, 0)) walls++;
            if (CDSPiece("StaticObj_Wall_MilCnc_4", hit, yaw, along, 20, 0)) walls++;
            if (CDSPiece("StaticObj_Wall_MilCnc_4", hit, yaw, -20, along, 90)) walls++;
            if (CDSPiece("StaticObj_Wall_MilCnc_4", hit, yaw, 20, along, 90)) walls++;
        }
        if (CDSPiece("Land_Mil_Tent_Big1_1", hit, yaw, -9, 10, 0)) made++;
        if (CDSPiece("Land_Mil_Tent_Big3", hit, yaw, 9, 10, 0)) made++;
        if (CDSPiece("Land_Mil_GuardTower", hit, yaw, -15, 15, 0)) made++;
        if (CDSPiece("Land_Mil_GuardTower", hit, yaw, 15, -15, 180)) made++;
        if (CDSPiece("Land_Mil_GuardBox_Green", hit, yaw, 7, -17, 0)) made++;
        if (CDSPiece("Land_Mil_Fortified_Nest_Small", hit, yaw, -7, -15, 180)) made++;
        if (CDSPiece("StaticObj_Wall_MilCncBarrier", hit, yaw, 0, -26, 0)) made++;
        if (CDSPiece("Fireplace", hit, yaw, 0, 2, 0)) made++;
        if (CDSPiece("Barrel_Green", hit, yaw, 3, 2, 0)) made++;
        if (CDSPiece("Barrel_Green", hit, yaw, -3, 2, 0)) made++;
        Object arms = CDSPiece("WoodenCrate", hit, yaw, -2, 6, 0);
        CDSFill(arms, armyLoot);
        Object medic = CDSPiece("SeaChest", hit, yaw, 2, 6, 0);
        CDSFill(medic, medicine);
        if (arms) made++;
        if (medic) made++;
        int posted = CDSGuards(hit, guards, soldiers, 4, 16, "West");
        string text = walls.ToString() + " wall pieces, " + made.ToString() + " of 12 buildings and items";
        text += ", " + posted.ToString() + " guards (fort).";
        return text;
    }

    // "ClassName PlayerName": one building or item where the player looks, its front towards the player.
    protected string CDSBuildOne(string argument)
    {
        string type, wanted;
        if (!CDSSplit(argument, type, wanted))
            return "Give a class name and a player name.";
        if (!GetGame().ConfigIsExisting("CfgVehicles " + type))
            return "No building or item called " + type + ".";
        PlayerBase player = PlayerBase.Cast(CDSFindPlayer(wanted));
        if (!player)
            return "No single player named " + wanted + " on the server.";
        vector hit, normal;
        if (!CDSLookPoint(player, hit, normal))
            return "Nothing in sight within 500 m. Look a little down at the ground.";
        vector back = player.GetPosition() - hit;
        if (!CDSPiece(type, hit, back.VectorToAngles()[0], 0, 0, 0))
            return "The game could not create " + type + ".";
        float away = vector.Distance(player.GetPosition(), hit);
        return type + " built " + Math.Round(away).ToString() + " m away.";
    }

    // "style guards PlayerName": a whole camp where the player looks (bandit, military, crash or survivor).
    protected string CDSCamp(string argument)
    {
        string style, rest, first, wanted;
        if (!CDSSplit(argument, style, rest) || !CDSSplit(rest, first, wanted))
            return "Give a style (bandit, military, crash, survivor), a number of guards and a player name.";
        style.ToLower();
        PlayerBase player = PlayerBase.Cast(CDSFindPlayer(wanted));
        if (!player)
            return "No single player named " + wanted + " on the server.";
        vector hit, normal;
        if (!CDSLookPoint(player, hit, normal))
            return "Nothing in sight within 500 m. Look a little down at the ground.";
        int guards = Math.Clamp(first.ToInt(), 0, 30);
        vector back = player.GetPosition() - hit;
        float yaw = back.VectorToAngles()[0];
        TStringArray civilians = {"ZmbM_CitizenASkinny_Brown", "ZmbM_HermitSkinny_Beige", "ZmbF_CitizenANormal_Blue", "ZmbM_FarmerFat_Green"};
        TStringArray soldiers = {"ZmbM_SoldierNormal", "ZmbM_PatrolNormal_Autumn", "ZmbM_PatrolNormal_Flat"};
        TStringArray wolves = {"Animal_CanisLupus_Grey", "Animal_CanisLupus_White"};
        TStringArray banditLoot = {"AKM", "Mag_AKM_30Rnd", "Mag_AKM_30Rnd", "AmmoBox_762x39_20Rnd", "BandageDressing", "BakedBeansCan", "Matchbox"};
        TStringArray armyLoot = {"M4A1", "Mag_STANAG_30Rnd", "Mag_STANAG_30Rnd", "AmmoBox_556x45_20Rnd", "PlateCarrierVest", "BallisticHelmet_Green"};
        TStringArray medicine = {"BandageDressing", "Morphine", "Epinephrine", "TetracyclineAntibiotics", "Canteen", "BakedBeansCan"};
        TStringArray survivorLoot = {"Mosin9130", "Ammo_762x54", "BandageDressing", "Canteen", "BakedBeansCan", "Matchbox", "HuntingKnife"};
        int made = 0;
        if (style == "bandit")
        {
            if (CDSPiece("MediumTent", hit, yaw, -5, 3, 90)) made++;
            if (CDSPiece("MediumTent", hit, yaw, 5, 3, -90)) made++;
            if (CDSPiece("Fireplace", hit, yaw, 0, 0, 0)) made++;
            if (CDSPiece("Barrel_Red", hit, yaw, 3, -3, 0)) made++;
            if (CDSPiece("Barrel_Blue", hit, yaw, -3, -3, 0)) made++;
            if (CDSPiece("Land_Mil_Fortified_Nest_Small", hit, yaw, 0, -9, 180)) made++;
            Object loot = CDSPiece("WoodenCrate", hit, yaw, 0, 5, 0);
            CDSFill(loot, banditLoot);
            if (loot) made++;
            return made.ToString() + " camp pieces, " + CDSGuards(hit, guards, civilians, 12, 22, "Raiders").ToString() + " guards (bandit).";
        }
        if (style == "military")
        {
            if (CDSPiece("Land_Mil_Tent_Big", hit, yaw, 0, 8, 0)) made++;
            if (CDSPiece("Land_Mil_Fortified_Nest_Small", hit, yaw, -9, -6, 200)) made++;
            if (CDSPiece("Land_Mil_Fortified_Nest_Small", hit, yaw, 9, -6, 160)) made++;
            if (CDSPiece("Land_Mil_Tower_Small", hit, yaw, -12, 10, 0)) made++;
            if (CDSPiece("Barrel_Green", hit, yaw, 5, 2, 0)) made++;
            Object arms = CDSPiece("WoodenCrate", hit, yaw, 3, 0, 0);
            CDSFill(arms, armyLoot);
            Object medic = CDSPiece("SeaChest", hit, yaw, -3, 0, 0);
            CDSFill(medic, medicine);
            if (arms) made++;
            if (medic) made++;
            return made.ToString() + " camp pieces, " + CDSGuards(hit, guards, soldiers, 12, 22, "West").ToString() + " guards (military).";
        }
        if (style == "crash")
        {
            if (CDSPiece("Wreck_Mi8_Crashed", hit, yaw, 0, 0, Math.RandomFloat(0, 360))) made++;
            Object first_crate = CDSPiece("WoodenCrate", hit, yaw, 8, 5, 0);
            CDSFill(first_crate, armyLoot);
            Object second_crate = CDSPiece("WoodenCrate", hit, yaw, -8, -5, 0);
            CDSFill(second_crate, medicine);
            if (first_crate) made++;
            if (second_crate) made++;
            return made.ToString() + " camp pieces, " + CDSGuards(hit, guards, soldiers, 12, 22, "Mercenaries").ToString() + " guards (crash).";
        }
        if (style == "survivor")
        {
            if (CDSPiece("LargeTent", hit, yaw, 0, 5, 0)) made++;
            if (CDSPiece("Fireplace", hit, yaw, 0, 0, 0)) made++;
            if (CDSPiece("Barrel_Blue", hit, yaw, 3, 0, 0)) made++;
            if (CDSPiece("Land_Misc_Toilet_Dry", hit, yaw, 9, 7, 0)) made++;
            Object stash = CDSPiece("SeaChest", hit, yaw, -3, 0, 0);
            CDSFill(stash, survivorLoot);
            if (stash) made++;
            return made.ToString() + " camp pieces, " + CDSGuards(hit, guards, wolves).ToString() + " guards (survivor).";
        }
        if (style == "fort")
            return CDSFort(hit, yaw, guards, soldiers, armyLoot, medicine);
        return "Unknown style. Use bandit, military, fort, crash or survivor.";
    }

    // Removes everything ServerLab spawned on a route or with spawn_look.
    protected string CDSHordeClear()
    {
        int removed = 0;
        foreach (Object zombie : m_CDSHorde)
        {
            if (zombie)
            {
                GetGame().ObjectDelete(zombie);
                removed++;
            }
        }
        m_CDSHorde.Clear();
        m_CDSWalkers.Clear();
        return removed.ToString() + " spawned removed.";
    }

    // "PlayerName": every infected still walking a route gets a new route to where the player looks.
    protected string CDSHordeTarget(string wanted)
    {
        PlayerBase player = PlayerBase.Cast(CDSFindPlayer(wanted));
        if (!player)
            return "No single player named " + wanted + " on the server.";
        vector hit, normal;
        if (!CDSLookPoint(player, hit, normal))
            return "Nothing in sight within 500 m.";
        int moved = 0;
        foreach (CDSWalker walker : m_CDSWalkers)
        {
            if (!walker.CDSZombie || !walker.CDSZombie.IsAlive())
                continue;
            array<vector> points = new array<vector>;
            points.Insert(walker.CDSZombie.GetPosition());
            points.Insert(hit);
            // A road horde keeps following the road to the new goal; others get a navmesh route.
            if (walker.CDSRoad)
                walker.CDSPoints = points;
            else
                walker.CDSPoints = CDSPath(points);
            walker.CDSNext = 1;
            walker.CDSStuck = 0;
            moved++;
        }
        if (moved == 0)
            return "No infected are walking a route now. Send a horde first.";
        return moved.ToString() + " infected now walk to " + Math.Round(hit[0]).ToString() + ", " + Math.Round(hit[2]).ToString() + ".";
    }

    // "count x z x z ...": the first point is where they appear.
    protected string CDSHordeRoute(string argument)
    {
        TStringArray parts = new TStringArray;
        argument.Split(" ", parts);
        if (parts.Count() < 5 || parts.Count() % 2 == 0)
            return "Give a count and two or more x z points.";
        array<vector> points = new array<vector>;
        for (int i = 1; i + 1 < parts.Count(); i += 2)
            points.Insert(Vector(parts[i].ToFloat(), 0, parts[i + 1].ToFloat()));
        return CDSRoute(Math.Clamp(parts[0].ToInt(), 1, 250), points);
    }

    // "count PlayerName": they come along the way the player looks, 100 m ahead, and walk past them.
    protected string CDSHordeAhead(string argument)
    {
        string first, wanted;
        if (!CDSSplit(argument, first, wanted))
            return "Give a count and a player name.";
        Man man = CDSFindPlayer(wanted);
        if (!man)
            return "No single player named " + wanted + " on the server.";
        vector at = man.GetPosition();
        vector ahead = man.GetDirection();
        ahead[1] = 0;
        ahead.Normalize();
        array<vector> points = new array<vector>;
        for (float step = 100; step > -101; step -= 50)
            points.Insert(at + ahead * step);
        return CDSRoute(Math.Clamp(first.ToInt(), 1, 250), points);
    }

    // "PlayerName": onto the roof of the nearest house within 200 m.
    protected string CDSRoof(string wanted)
    {
        Man man = CDSFindPlayer(wanted);
        if (!man)
            return "No single player named " + wanted + " on the server.";
        PlayerBase player = PlayerBase.Cast(man);
        if (player && player.GetParent())
            return man.GetIdentity().GetName() + " is in a vehicle; ask them to get out first.";
        vector at = man.GetPosition();
        array<Object> objects = new array<Object>;
        array<CargoBase> proxies = new array<CargoBase>;
        GetGame().GetObjectsAtPosition(at, 200, objects, proxies);
        Object best;
        vector roof;
        float nearest = 1000000;
        foreach (Object thing : objects)
        {
            if (!House.Cast(thing))
                continue;
            vector centre = thing.GetPosition();
            float ground = GetGame().SurfaceY(centre[0], centre[2]);
            vector hit, normal;
            int component;
            set<Object> found = new set<Object>;
            if (!DayZPhysics.RaycastRV(Vector(centre[0], ground + 40, centre[2]), Vector(centre[0], ground - 1, centre[2]), hit, normal, component, found, null, man, false, false, ObjIntersectGeom))
                continue;
            // A roof, not the ground: at least three metres up and a fairly flat spot.
            if (hit[1] - ground < 3 || normal[1] < 0.5)
                continue;
            float distance = vector.Distance(at, centre);
            if (distance < nearest)
            {
                nearest = distance;
                best = thing;
                roof = hit;
            }
        }
        if (!best)
            return "No house roof found within 200 m.";
        roof[1] = roof[1] + 0.2;
        man.SetPosition(roof);
        return man.GetIdentity().GetName() + " is on the roof of " + best.GetType() + ", " + Math.Round(nearest).ToString() + " m away.";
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
            else if (command.CDSCommandName == "horde_route")
                result.CDSText = CDSHordeRoute(command.CDSArgument);
            else if (command.CDSCommandName == "horde_ahead")
                result.CDSText = CDSHordeAhead(command.CDSArgument);
            else if (command.CDSCommandName == "roof")
                result.CDSText = CDSRoof(command.CDSArgument);
            else if (command.CDSCommandName == "look")
                result.CDSText = CDSLook(command.CDSArgument);
            else if (command.CDSCommandName == "horde_target")
                result.CDSText = CDSHordeTarget(command.CDSArgument);
            else if (command.CDSCommandName == "horde_look")
                result.CDSText = CDSHordeLook(command.CDSArgument);
            else if (command.CDSCommandName == "horde_forward")
                result.CDSText = CDSHordeForward(command.CDSArgument);
            else if (command.CDSCommandName == "surface")
                result.CDSText = CDSSurface(command.CDSArgument);
            else if (command.CDSCommandName == "horde_clear")
                result.CDSText = CDSHordeClear();
            else if (command.CDSCommandName == "horde_status")
                result.CDSText = CDSHordeStatus();
            else if (command.CDSCommandName == "mark")
                result.CDSText = CDSMark(command.CDSArgument);
            else if (command.CDSCommandName == "mark_clear")
            {
                m_CDSMarks.Clear();
                result.CDSText = "Checkpoints cleared.";
            }
            else if (command.CDSCommandName == "horde_marks")
                result.CDSText = CDSHordeMarks(command.CDSArgument);
            else if (command.CDSCommandName == "horde_speed")
                result.CDSText = CDSHordeSpeed(command.CDSArgument);
            else if (command.CDSCommandName == "spawn_look")
                result.CDSText = CDSSpawnLook(command.CDSArgument);
            else if (command.CDSCommandName == "build")
                result.CDSText = CDSBuildOne(command.CDSArgument);
            else if (command.CDSCommandName == "camp")
                result.CDSText = CDSCamp(command.CDSArgument);
            else if (command.CDSCommandName == "give")
                result.CDSText = CDSGive(command.CDSArgument);
            else if (command.CDSCommandName == "kit")
                result.CDSText = CDSKit(command.CDSArgument);
            else if (command.CDSCommandName == "hardcore")
                result.CDSText = CDSHardcoreSwitch(command.CDSArgument);
            else if (command.CDSCommandName == "zombies")
                result.CDSText = CDSZombieRules(command.CDSArgument);
            else if (command.CDSCommandName == "ai_spawn")
                result.CDSText = CDSAISpawn(command.CDSArgument);
            else if (command.CDSCommandName == "ai_patrol")
                result.CDSText = CDSAIPatrol(command.CDSArgument);
            else if (command.CDSCommandName == "ai_clear")
                result.CDSText = CDSAIClear();
            else if (command.CDSCommandName == "ai_status")
                result.CDSText = CDSAIStatus();
            else if (command.CDSCommandName == "ai_rule")
                result.CDSText = CDSAIRule(command.CDSArgument);
            else if (command.CDSCommandName == "nudge")
                result.CDSText = CDSNudge(command.CDSArgument);
            else if (command.CDSCommandName == "godmode")
                result.CDSText = CDSGodmode(command.CDSArgument);
            else if (command.CDSCommandName == "ammo")
                result.CDSText = CDSUnlimitedAmmo(command.CDSArgument);
            else if (command.CDSCommandName == "convoy")
                result.CDSText = CDSConvoy(command.CDSArgument);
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
        m_CDSGuardWait += timeslice;
        if (m_CDSGuardWait >= 0.25)
        {
            CDSWatchGuards(m_CDSGuardWait);
            CDSKeepAmmo();
            m_CDSGuardWait = 0;
        }
        m_CDSSteerWait += timeslice;
        if (m_CDSSteerWait >= 0.5)
        {
            m_CDSSteerWait = 0;
            if (m_CDSWalkers.Count() > 0)
                CDSSteer();
        }
        m_CDSHordeLogWait += timeslice;
        if (m_CDSHordeLogWait >= 10)
        {
            m_CDSHordeLogWait = 0;
            CDSKeepGods();
            if (m_CDSWalkers.Count() > 0)
                Print("[CDS Telemetry] Horde: " + CDSHordeStatus());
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
