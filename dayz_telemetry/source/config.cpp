class CfgPatches
{
    class CDS_Telemetry
    {
        units[]={};
        weapons[]={};
        requiredVersion=0.1;
        requiredAddons[]={"DZ_Data","DZ_Scripts"};
    };
};
class CfgMods
{
    class CDS_Telemetry
    {
        dir="CDSTelemetry";
        name="CDS Telemetry";
        type="mod";
        defines[]={"SERVERLAB_API"};
        dependencies[]={"Game","World","Mission"};
        class defs
        {
            class gameScriptModule
            {
                value="";
                files[]={"CDSTelemetry/scripts/3_Game"};
            };
            class worldScriptModule
            {
                value="";
                files[]={"CDSTelemetry/scripts/4_World"};
            };
            class missionScriptModule
            {
                value="";
                files[]={"CDSTelemetry/scripts/5_Mission"};
            };
        };
    };
};
