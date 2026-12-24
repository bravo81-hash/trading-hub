import json,subprocess,sys,time,os,urllib.parse
T="^GSPC ^NDX ^RUT ^VIX ^VIX3M ^VIX9D ^SKEW ^IRX ^PUT ^PPUT ^CLL ^VXTH ^BXM SPY QQQ IWM SH PSQ RWM SDS TLT IEF SHY BIL GLD UUP DBC USO XLE XLF XLK XLV XLP XLU XLI XLB XLY EEM EFA HYG VIXY VXX VIXM TAIL BTAL DBMF KMLM CTA AQMIX RYMFX WTMF PQTIX CAOS ^GSPTSE ES=F NQ=F ZN=F ZB=F GC=F CL=F HG=F NG=F ZC=F ZS=F ZW=F SI=F 6E=F 6J=F 6A=F 6B=F RTY=F DX-Y.NYB".split()
for t in T:
    f="d/"+t.replace("^","_").replace("=","_")+".json"
    u=f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(t)}?period1=0&period2=1798000000&interval=1d&events=div"
    subprocess.run(["curl","-s","-A","Mozilla/5.0",u,"-o",f]);time.sleep(.3)
    try:
        r=json.load(open(f))["chart"]["result"][0];ts=r["timestamp"]
        print(t,len(ts),time.strftime("%Y-%m-%d",time.gmtime(ts[0])),time.strftime("%Y-%m-%d",time.gmtime(ts[-1])),end=" | ")
    except Exception as e: print(t,"FAIL",end=" | ")
