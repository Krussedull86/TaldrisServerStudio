// Optional bridge, loaded only on servers that run Triumph's Moving AI Convoy.
// It only calls that mod's public API (AIConvoyManager.Trigger / TriggerRandom),
// as its README invites; nothing of that mod is copied or changed.
// CDSTelemetry finds this class by name, so CDSTelemetry itself never needs the convoy mod.
class CDSConvoyBridge
{
    bool CDSGo(string route)
    {
        if (route == "")
            return AIConvoyManager.TriggerRandom();
        return AIConvoyManager.Trigger(route);
    }
}
