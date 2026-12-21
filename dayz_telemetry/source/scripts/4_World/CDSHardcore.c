// Rules for every infected on the server, set with the "zombies" command.
class CDSHardcore
{
    // Where a hit can kill: "any" (the game decides) or "head" (only the head; other hits do nothing).
    static string KillMelee = "any";
    static string KillGun = "any";
    // Leg hits make them crawl (with head-only kills).
    static bool LegCrawl = true;
    // Highest speed while hunting: 0 = the game decides, 1 walk, 2 jog, 3 sprint.
    static int SpeedCap;
    static bool Climb = true;
    // Damage they do to players, as a factor (1 = normal).
    static float Strength = 1;
    // Damage they take is divided by this (1 = normal).
    static float Toughness = 1;
    // Seconds they hunt before they give up (0 = no limit).
    static float ChaseTime;
    // Kept for the older "hardcore" command.
    static bool Enabled;

    static bool HeadOnly()
    {
        return KillMelee == "head" || KillGun == "head";
    }

    static void SetHardcore(bool on)
    {
        Enabled = on;
        if (on)
        {
            KillMelee = "head";
            KillGun = "head";
        }
        else
        {
            KillMelee = "any";
            KillGun = "any";
        }
    }

    // Rules are read on every hit; this only undoes damage switched off by an older build.
    static void Apply(ZombieBase zombie)
    {
        if (zombie && zombie.IsAlive())
            zombie.SetAllowDamage(true);
    }

    static string Describe()
    {
        string text = "melee kills: " + KillMelee + ", guns kill: " + KillGun;
        text += ", speed cap: " + SpeedCap.ToString() + ", climb: " + Climb.ToString();
        text += ", strength: " + Strength.ToString() + ", toughness: " + Toughness.ToString();
        text += ", chase seconds: " + ChaseTime.ToString();
        return text;
    }
}

modded class ZombieBase
{
    protected float m_CDSChased;
    protected float m_CDSCalm;
    protected bool m_CDSCapped;

    override bool HandleVault(int pCurrentCommandID, DayZInfectedInputController pInputController, float pDt)
    {
        if (!CDSHardcore.Climb && pCurrentCommandID != DayZInfectedConstants.COMMANDID_VAULT)
            return false;
        return super.HandleVault(pCurrentCommandID, pInputController, pDt);
    }

    override bool ModCommandHandlerBefore(float pDt, int pCurrentCommandID, bool pCurrentCommandFinished)
    {
        if (GetGame().IsServer() && IsAlive())
            CDSRules(pDt);
        return super.ModCommandHandlerBefore(pDt, pCurrentCommandID, pCurrentCommandFinished);
    }

    protected void CDSRules(float pDt)
    {
        DayZInfectedInputController input = GetInputController();
        if (!input)
            return;
        bool chasing = input.GetMindState() >= DayZInfectedConstants.MINDSTATE_CHASE;
        // Give up after the chase time: calm for 10 s, then free again.
        if (m_CDSCalm > 0)
        {
            m_CDSCalm -= pDt;
            if (m_CDSCalm <= 0)
                input.OverrideAlertLevel(false, false, 0, 0);
        }
        else if (chasing && CDSHardcore.ChaseTime > 0)
        {
            m_CDSChased += pDt;
            if (m_CDSChased > CDSHardcore.ChaseTime)
            {
                m_CDSChased = 0;
                m_CDSCalm = 10;
                input.OverrideAlertLevel(true, false, 0, 0);
            }
        }
        else if (!chasing)
            m_CDSChased = 0;
        // Speed cap while hunting.
        if (chasing && CDSHardcore.SpeedCap > 0)
        {
            input.OverrideMovementSpeed(true, CDSHardcore.SpeedCap);
            m_CDSCapped = true;
        }
        else if (m_CDSCapped)
        {
            input.OverrideMovementSpeed(false, 0);
            m_CDSCapped = false;
        }
    }

    // Called right before a hit's damage is applied; false means no damage.
    override bool EEOnDamageCalculated(TotalDamageResult damageResult, int damageType, EntityAI source, int component, string dmgZone, string ammo, vector modelPos, float speedCoef)
    {
        if (!super.EEOnDamageCalculated(damageResult, damageType, source, component, dmgZone, ammo, modelPos, speedCoef))
            return false;
        if (!GetGame().IsServer() || !IsAlive())
            return true;
        string rule = CDSHardcore.KillGun;
        if (damageType == DamageType.CLOSE_COMBAT)
            rule = CDSHardcore.KillMelee;
        if (rule != "head" && CDSHardcore.Toughness == 1)
            return true;
        string zone = dmgZone;
        zone.ToLower();
        if (rule == "head")
        {
            if (zone == "head" || zone == "brain" || zone == "neck")
            {
                SetHealth("", "", 0);
                return false;
            }
            bool leg = zone == "leftleg" || zone == "rightleg";
            if (leg && CDSHardcore.LegCrawl && !m_IsCrawling && m_CrawlTransition == -1)
            {
                SetHealth(dmgZone, "Health", 0);
                int crawl = -1;
                if (EvaluateCrawlTransitionAnimation(source, dmgZone, ammo, crawl))
                    m_CrawlTransition = crawl;
            }
            return false;
        }
        // Tougher (or weaker): the hit's damage divided by the toughness.
        float damage = 0;
        if (damageResult)
            damage = damageResult.GetDamage("", "Health");
        float left = GetHealth("", "Health") - damage / CDSHardcore.Toughness;
        if (left <= 0)
            return true;
        SetHealth("", "Health", left);
        return false;
    }
}

modded class PlayerBase
{
    override void EEHitBy(TotalDamageResult damageResult, int damageType, EntityAI source, int component, string dmgZone, string ammo, vector modelPos, float speedCoef)
    {
        super.EEHitBy(damageResult, damageType, source, component, dmgZone, ammo, modelPos, speedCoef);
        if (!GetGame().IsServer() || CDSHardcore.Strength == 1 || !ZombieBase.Cast(source) || !IsAlive() || !damageResult)
            return;
        // Give back (or take more of) what the infected took.
        float back = 1 - CDSHardcore.Strength;
        AddHealth("", "Health", damageResult.GetDamage("", "Health") * back);
        AddHealth("", "Blood", damageResult.GetDamage("", "Blood") * back);
        AddHealth("", "Shock", damageResult.GetDamage("", "Shock") * back);
    }
}
