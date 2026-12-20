# ServerLab server mod — telemetry and mod API

This addon sends DayZ server telemetry and events to ServerLab, and lets other server mods exchange data with it. Clients do not need it. Use `-serverMod`, not a client mod list. It does not change player inventory, loot settings or persistence.

Recommended installation: stop the selected server, open ServerLab → Live analytics → Collection settings, enable collection, then choose Install / update server-only bridge. Restart the server. Each profile gets a bridge ID and config under `<profiles>/CDSTelemetry/config.json`.

The bridge writes alternating `snapshot0.json` and `snapshot1.json` files. The local agent validates source, schema, freshness, sizes and coordinates. No Discord token, web service or client RPC is used. Engine FPS uses native GetAvgFPS/GetMinFPS/GetMaxFPS with 64-frame windows. Script-update rate/frame times are measured separately from MissionServer.OnUpdate; network tick rate is not guessed.

Collection interval is 2–60 seconds. Positions are optional; display names and local loot scanning are off by default. Temporary session slots are used instead of Steam IDs. Optional loot sampling covers one rotating player's area every 15 seconds, radius 25–200 m, up to 250 ground items. It reports sample age and truncation. Counts of infected and vehicles refer only to that area, not the entire server.

Manual use: extract @CDSTelemetry to the server folder, load it using -serverMod, and copy the example config to the profiles folder as CDSTelemetry/config.json. Set BridgeId to a unique 32-character hexadecimal value and Enabled to true. Enable matching collection in Studio. Studio's installer normally handles this automatically.

Build the PBO from source with `python scripts/build_telemetry.py` in the Studio repository. The PBO is an uncompressed container; no private signing key is required for server-only use. Enforce compilation and operation must be checked on a DayZ test server before production use.

## Events

With **Events** on, the mod reports deaths and their cause, infected killed, shots (counted per 100 m square), players joining and leaving, base parts built and destroyed, and tents placed. It also lists cars and boats. Events have a time, a place and a short text. The mod adds no player names or IDs; other mods decide what they put in their own text, so do not put personal data there.

Events are written to a ring of 120 files. ServerLab stores each one once and keeps them as long as the history retention. If more than 1000 wait at the same time, the rest are skipped and counted.

## API for other server mods

Guard every call, so your mod also works without this addon. The addon must load before yours.

```c
#ifdef SERVERLAB_API
// Data out: something that happened at a place. Type: lower case letters, digits and _.
ServerLabApi.Event("MyMod", "airdrop_landed", crate.GetPosition(), "Military", 1);

// Data out: a value ServerLab shows as it is now.
ServerLabApi.Metric("MyMod", "money_in_bank", total);

// Commands in: register the name once at start, then handle it.
ServerLabApi.RegisterCommand("mymod_airdrop");
ServerLabApi.OnCommand().Insert(OnServerLabCommand);
#endif

void OnServerLabCommand(string name, string argument)
{
    if (name == "mymod_airdrop")
        SpawnAirdrop(argument);
}
```

Your own events are counted under **Live analytics → Events & mod API**.

## Commands

Commands are off until **Let ServerLab send commands** is turned on for that server. Only names registered by a mod on the server can be sent, one at a time, with an argument of up to 200 characters. Each is run once and written to the ServerLab log. Built in: `ping`, `overcast` and `fog` (0 to 1). Phones and AI assistants cannot send them.

Commands and events are files in the server's profile folder. Anyone who can write to that folder can send commands, so keep it private.
