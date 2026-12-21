// The API other server mods use to exchange data with ServerLab. See README.md for examples.
// Wrap calls in "#ifdef SERVERLAB_API" so a mod also works without this addon.
class ServerLabEvent
{
    float CDSUptime;
    string CDSSource;
    string CDSType;
    float CDSX;
    float CDSZ;
    string CDSText;
    float CDSAmount;
    string CDSActor;
    string CDSActorId;
};
class ServerLabMetric
{
    string CDSSource;
    string CDSName;
    float CDSValue;
};
class ServerLabVehicle
{
    string CDSType;
    float CDSX;
    float CDSZ;
    float CDSHealth;
};
class ServerLabApi
{
    static const int VERSION = 1;
    protected static const int MAX_QUEUE = 1000;
    protected static const int MAX_METRICS = 100;
    protected static const int MAX_COMMANDS = 50;
    protected static bool s_Active = false;
    protected static bool s_Names = false;
    protected static bool s_Ids = false;
    protected static int s_Dropped = 0;
    protected static ref array<ref ServerLabEvent> s_Events = new array<ref ServerLabEvent>;
    protected static ref map<string, ref ServerLabMetric> s_Metrics = new map<string, ref ServerLabMetric>;
    protected static ref map<string, float> s_Shots = new map<string, float>;
    protected static ref array<string> s_Commands = new array<string>;
    protected static ref array<EntityAI> s_Vehicles = new array<EntityAI>;
    protected static ref ScriptInvoker s_OnCommand = new ScriptInvoker;

    // True while ServerLab collects events on this server.
    static bool IsActive()
    {
        return s_Active;
    }

    static void SetActive(bool active)
    {
        s_Active = active;
    }

    // Whether events may carry who did them: the name and the Steam ID, each only when the owner turned it on.
    static void SetPrivacy(bool names, bool ids)
    {
        s_Names = names;
        s_Ids = ids;
    }

    // Something a player did. Who it was is only recorded as far as the owner allowed.
    static void PlayerEvent(string source, string type, Man player, vector position, string text = "", float amount = 1)
    {
        Event(source, type, position, text, amount);
        if (!s_Active || s_Events.Count() == 0 || !player || !player.GetIdentity())
            return;
        ServerLabEvent entry = s_Events[s_Events.Count() - 1];
        if (s_Names)
            entry.CDSActor = Short(player.GetIdentity().GetName(), 64);
        if (s_Ids)
            entry.CDSActorId = player.GetIdentity().GetPlainId();
    }

    // Something that happened at a place. Use lower case letters, digits and _ in type.
    static void Event(string source, string type, vector position, string text = "", float amount = 1)
    {
        if (!s_Active)
            return;
        if (s_Events.Count() >= MAX_QUEUE)
        {
            s_Dropped++;
            return;
        }
        ServerLabEvent entry = new ServerLabEvent;
        entry.CDSUptime = GetGame().GetTickTime();
        entry.CDSSource = Short(source, 40);
        entry.CDSType = Short(type, 40);
        entry.CDSX = position[0];
        entry.CDSZ = position[2];
        entry.CDSText = Short(text, 120);
        entry.CDSAmount = amount;
        s_Events.Insert(entry);
    }

    // A number that changes over time, such as an economy total. The latest value is kept.
    static void Metric(string source, string name, float value)
    {
        string key = source + "/" + name;
        ServerLabMetric entry;
        if (!s_Metrics.Find(key, entry))
        {
            if (s_Metrics.Count() >= MAX_METRICS)
                return;
            entry = new ServerLabMetric;
            entry.CDSSource = Short(source, 40);
            entry.CDSName = Short(name, 40);
            s_Metrics.Set(key, entry);
        }
        entry.CDSValue = value;
    }

    // Makes a command available in ServerLab. Only registered names can be sent to the server.
    static void RegisterCommand(string name)
    {
        if (name != "" && name.Length() <= 40 && s_Commands.Count() < MAX_COMMANDS && s_Commands.Find(name) < 0)
            s_Commands.Insert(name);
    }

    // Insert a method with the parameters (string name, string argument).
    static ScriptInvoker OnCommand()
    {
        return s_OnCommand;
    }

    static bool IsRegistered(string name)
    {
        return s_Commands.Find(name) >= 0;
    }

    // Shots are counted per 100 m square, because automatic fire would fill the queue.
    static void CountShot(vector position)
    {
        if (!s_Active)
            return;
        int x = Math.Floor(position[0] / 100);
        int z = Math.Floor(position[2] / 100);
        string key = x.ToString() + " " + z.ToString();
        float count = 0;
        s_Shots.Find(key, count);
        s_Shots.Set(key, count + 1);
    }

    static void AddVehicle(EntityAI vehicle)
    {
        if (vehicle && s_Vehicles.Find(vehicle) < 0)
            s_Vehicles.Insert(vehicle);
    }

    static void RemoveVehicle(EntityAI vehicle)
    {
        int index = s_Vehicles.Find(vehicle);
        if (index >= 0)
            s_Vehicles.Remove(index);
    }

    // The methods below are used by the bridge itself.
    static int TakeEvents(array<ref ServerLabEvent> target, int most)
    {
        for (int s = 0; s < s_Shots.Count(); s++)
        {
            array<string> cell = new array<string>;
            s_Shots.GetKey(s).Split(" ", cell);
            vector center = Vector(cell[0].ToInt() * 100 + 50, 0, cell[1].ToInt() * 100 + 50);
            Event("game", "shot", center, "", s_Shots.GetElement(s));
        }
        s_Shots.Clear();
        while (s_Events.Count() > 0 && target.Count() < most)
        {
            target.Insert(s_Events[0]);
            s_Events.RemoveOrdered(0);
        }
        int dropped = s_Dropped;
        s_Dropped = 0;
        return dropped;
    }

    static void CopyMetrics(array<ref ServerLabMetric> target)
    {
        for (int i = 0; i < s_Metrics.Count(); i++)
            target.Insert(s_Metrics.GetElement(i));
    }

    static void CopyCommands(array<string> target)
    {
        for (int i = 0; i < s_Commands.Count(); i++)
            target.Insert(s_Commands[i]);
    }

    static void CopyVehicles(array<ref ServerLabVehicle> target, int most)
    {
        for (int i = s_Vehicles.Count() - 1; i >= 0; i--)
        {
            EntityAI vehicle = s_Vehicles[i];
            if (!vehicle)
            {
                s_Vehicles.Remove(i);
                continue;
            }
            if (target.Count() >= most)
                continue;
            vector position = vehicle.GetPosition();
            ServerLabVehicle entry = new ServerLabVehicle;
            entry.CDSType = vehicle.GetType();
            entry.CDSX = position[0];
            entry.CDSZ = position[2];
            entry.CDSHealth = vehicle.GetHealth01("", "") * 100;
            target.Insert(entry);
        }
    }

    protected static string Short(string text, int most)
    {
        if (text.Length() > most)
            return text.Substring(0, most);
        return text;
    }
};
