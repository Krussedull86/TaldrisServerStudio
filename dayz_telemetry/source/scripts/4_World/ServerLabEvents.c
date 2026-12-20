// Built-in events. No names or player IDs are recorded, only what happened and where.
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
            ServerLabApi.Event("game", "player_death", GetPosition(), cause, distance);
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
        ServerLabApi.Event("game", "base_built", GetPosition(), GetType() + " " + part_name);
    }
    override void OnPartDestroyedServer(Man player, string part_name, int action_id, bool destroyed_by_connected_part = false)
    {
        super.OnPartDestroyedServer(player, part_name, action_id, destroyed_by_connected_part);
        ServerLabApi.Event("game", "base_destroyed", GetPosition(), GetType() + " " + part_name);
    }
};
modded class TentBase
{
    override void OnPlacementComplete(Man player, vector position = "0 0 0", vector orientation = "0 0 0")
    {
        super.OnPlacementComplete(player, position, orientation);
        if (GetGame().IsServer())
            ServerLabApi.Event("game", "tent_placed", GetPosition(), GetType());
    }
};
