// Hardcore infected, switched on with the "hardcore" command: only a hit to the head kills,
// and a hit to a leg makes them crawl.
class CDSHardcore
{
    static bool Enabled;

    // Turns hardcore on or off for one infected (damage stays off; hits are handled in EEHitBy).
    static void Apply(ZombieBase zombie)
    {
        if (zombie && zombie.IsAlive())
            zombie.SetAllowDamage(!Enabled);
    }
}

modded class ZombieBase
{
    override void EEInit()
    {
        super.EEInit();
        if (GetGame().IsServer() && CDSHardcore.Enabled)
            CDSHardcore.Apply(this);
    }

    override void EEHitBy(TotalDamageResult damageResult, int damageType, EntityAI source, int component, string dmgZone, string ammo, vector modelPos, float speedCoef)
    {
        if (GetGame().IsServer() && CDSHardcore.Enabled && IsAlive())
        {
            string zone = dmgZone;
            zone.ToLower();
            if (zone == "head" || zone == "brain")
            {
                SetAllowDamage(true);
                SetHealth("", "", 0);
            }
            else if ((zone == "leftleg" || zone == "rightleg") && !m_IsCrawling && m_CrawlTransition == -1)
            {
                SetAllowDamage(true);
                SetHealth(dmgZone, "Health", 0);
                SetAllowDamage(false);
            }
        }
        super.EEHitBy(damageResult, damageType, source, component, dmgZone, ammo, modelPos, speedCoef);
    }
}
