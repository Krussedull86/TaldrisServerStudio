class CfgPatches
{
    class CDS_ConvoyBridge
    {
        units[]={};
        weapons[]={};
        requiredVersion=0.1;
        requiredAddons[]={"DZ_Data","DZ_Scripts","CDS_Telemetry","AIConvoy"};
    };
};
class CfgMods
{
    class CDS_ConvoyBridge
    {
        dir="CDSConvoyBridge";
        name="ServerLab bridge for Moving AI Convoy";
        type="mod";
        dependencies[]={"Mission"};
        class defs
        {
            class missionScriptModule
            {
                value="";
                files[]={"CDSConvoyBridge/scripts/5_Mission"};
            };
        };
    };
};
