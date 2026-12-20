// Built-in events. Who did something is recorded only when the owner turned on names or player IDs.
modded class PlayerBase
{
    override void EEKilled(Object killer)
    {
        if (GetGame().IsServer() && ServerLabApi.IsActive())
        {
            string cause = "other";
            float distance = 0;
            EntityAI source = EntityAI.Cast(killer);
            if (source)
            {
                EntityAI root = source.GetHierarchyRoot();
                if (root == this)
                    cause = "self";
                else if (PlayerBase.Cast(root))
                {
                    cause = "player";
                    distance = vector.Distance(root.GetPosition(), GetPosition());
                }
                else if (root.IsInherited(ZombieBase))
                    cause = "infected";
                else if (root.IsInherited(AnimalBase))
                    cause = "animal";
                else if (root.IsInherited(Transport))
                    cause = "vehicle";
            }
            ServerLabApi.PlayerEvent("game", "player_death", this, GetPosition(), cause, distance);
            if (cause == "player")
            {
                PlayerBase killerPlayer = PlayerBase.Cast(source.GetHierarchyRoot());
                string victim = "";
                if (GetIdentity())
                    victim = GetIdentity().GetName();
                ServerLabApi.PlayerEvent("game", "player_kill", killerPlayer, killerPlayer.GetPosition(), victim, distance);
            }
        }
        super.EEKilled(killer);
    }
};
modded class ZombieBase
{
    override void EEKilled(Object killer)
    {
        if (GetGame().IsServer())
            ServerLabApi.Event("game", "infected_death", GetPosition(), GetType());
        super.EEKilled(killer);
    }
};
modded class Weapon_Base
{
    override void OnFire(int muzzle_index)
    {
        super.OnFire(muzzle_index);
        if (GetGame().IsServer())
            ServerLabApi.CountShot(GetHierarchyRoot().GetPosition());
    }
};
modded class CarScript
{
    override void EEInit()
    {
        super.EEInit();
        if (GetGame().IsServer())
            ServerLabApi.AddVehicle(this);
    }
    override void EEDelete(EntityAI parent)
    {
        ServerLabApi.RemoveVehicle(this);
        super.EEDelete(parent);
    }
};
modded class BoatScript
{
    override void EEInit()
    {
        super.EEInit();
        if (GetGame().IsServer())
            ServerLabApi.AddVehicle(this);
    }
    override void EEDelete(EntityAI parent)
    {
        ServerLabApi.RemoveVehicle(this);
        super.EEDelete(parent);
    }
};
modded class BaseBuildingBase
{
    override void OnPartBuiltServer(notnull Man player, string part_name, int action_id)
    {
        super.OnPartBuiltServer(player, part_name, action_id);
        ServerLabApi.PlayerEvent("game", "base_built", player, GetPosition(), GetType() + " " + part_name);
    }
    override void OnPartDestroyedServer(Man player, string part_name, int action_id, bool destroyed_by_connected_part = false)
    {
        super.OnPartDestroyedServer(player, part_name, action_id, destroyed_by_connected_part);
        ServerLabApi.PlayerEvent("game", "base_destroyed", player, GetPosition(), GetType() + " " + part_name);
    }
};
modded class TentBase
{
    override void OnPlacementComplete(Man player, vector position = "0 0 0", vector orientation = "0 0 0")
    {
        super.OnPlacementComplete(player, position, orientation);
        if (GetGame().IsServer())
            ServerLabApi.PlayerEvent("game", "tent_placed", player, GetPosition(), GetType());
    }
};
modded class ItemBase
{
    // Picked up from the ground, or dropped on it, by a player.
    override void EEItemLocationChanged(notnull InventoryLocation oldLoc, notnull InventoryLocation newLoc)
    {
        super.EEItemLocationChanged(oldLoc, newLoc);
        if (!GetGame().IsServer() || !ServerLabApi.IsActive())
            return;
        bool fromGround = oldLoc.GetType() == InventoryLocationType.GROUND;
        bool toGround = newLoc.GetType() == InventoryLocationType.GROUND;
        if (fromGround == toGround)
            return;
        Man player = null;
        EntityAI holder = newLoc.GetParent();
        if (toGround)
            holder = oldLoc.GetParent();
        if (holder)
            player = holder.GetHierarchyRootPlayer();
        if (!player)
            return;
        string kind = "item_picked";
        if (toGround)
            kind = "item_dropped";
        ServerLabApi.PlayerEvent("game", kind, player, player.GetPosition(), GetType());
    }
};
