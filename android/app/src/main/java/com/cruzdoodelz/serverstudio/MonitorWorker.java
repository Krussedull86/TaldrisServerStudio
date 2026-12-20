package com.cruzdoodelz.serverstudio;

import android.content.Context;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Intent;
import androidx.annotation.NonNull;
import androidx.work.Worker;
import androidx.work.WorkerParameters;
import org.json.JSONObject;
import org.json.JSONArray;

public final class MonitorWorker extends Worker {
    public MonitorWorker(@NonNull Context context,@NonNull WorkerParameters params){super(context,params);}
    @NonNull public Result doWork(){
        Context ctx=getApplicationContext();
        try{
            JSONObject root=Vault.read(ctx);if(!root.optBoolean("monitor",false))return Result.success();JSONArray list=root.getJSONArray("connections");
            for(int i=0;i<list.length();i++){
                JSONObject c=list.getJSONObject(i);
                android.content.SharedPreferences monitor=ctx.getSharedPreferences("monitor-state",Context.MODE_PRIVATE);String monitorKey=Integer.toHexString(c.getString("token").hashCode());
                try{
                    JSONObject status=Api.call(c,"/v1/request",new JSONObject().put("method","status"),false);JSONArray servers=status.getJSONArray("servers");JSONObject old=c.optJSONObject("cache");
                    if(old!=null){JSONArray previous=old.optJSONArray("servers");if(previous!=null)for(int n=0;n<servers.length();n++){JSONObject current=servers.getJSONObject(n);for(int j=0;j<previous.length();j++){JSONObject prior=previous.getJSONObject(j);if(prior.optString("id").equals(current.optString("id"))&&prior.optBoolean("running")&&!current.optBoolean("running"))notify(ctx,current.optString("id"),current.optString("name")+" is not running",planned(prior,status.optDouble("at",0)));}}}
                    Vault.cache(ctx,c,status);
                    if(monitor.getInt(monitorKey,0)>=2)notify(ctx,monitorKey,"Host is reachable again",c.optString("name","Host")+" answered the latest check.");
                    monitor.edit().putInt(monitorKey,0).apply();
                }catch(Exception error){
                    int failures=Math.min(100,monitor.getInt(monitorKey,0)+1);monitor.edit().putInt(monitorKey,failures).apply();
                    if(failures==2)notify(ctx,monitorKey,"Cannot reach the host",c.optString("name","Host")+" did not answer two checks in a row. The servers may still be running.");
                    // A network/access failure is not reported as a confirmed crash.
                }
            }
        }catch(Exception error){return Result.failure();}
        return Result.success();
    }
    /** A planned restart can look like a stop, so the alert says what was due. */
    private static String planned(JSONObject prior,double now){
        double due=prior.optDouble("restart_at",0);
        if(due<=0||due>now+60||now-due>=1800)return "No stop was planned. Open ServerLab to check it.";
        return prior.optString("next_action").equals("stop")?"It was stopped as planned.":"A planned stop or restart was due, so it may be starting again. Open ServerLab to check.";
    }
    private static void notify(Context ctx,String id,String title,String message){
        try{NotificationManager manager=ctx.getSystemService(NotificationManager.class);manager.createNotificationChannel(new NotificationChannel("cds-monitor","Server alerts",NotificationManager.IMPORTANCE_DEFAULT));PendingIntent open=PendingIntent.getActivity(ctx,0,new Intent(ctx,MainActivity.class),PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);manager.notify(id.hashCode(),new android.app.Notification.Builder(ctx,"cds-monitor").setSmallIcon(R.drawable.ic_notification).setContentTitle(title).setContentText(message).setContentIntent(open).setAutoCancel(true).build());}catch(SecurityException ignored){}
    }
}
