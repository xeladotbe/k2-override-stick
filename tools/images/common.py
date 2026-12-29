"""Shared by the scripts here: colours, and the movement measured between nozzle and bed on a K2 Plus (50 C, 44 minutes)."""
import math, os
import numpy as np
OUT=os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','..','docs','images','')
CY,OR,BR,BG,FG='#4fd8eb','#ff8a3d','#e0ab57','#0f1722','#e8eef5'
F="font-family=\"-apple-system,'Segoe UI',Helvetica,Arial,sans-serif\""
r=lambda v:('%.1f'%v).rstrip('0').rstrip('.')
# One pattern (4th order polynomial, 1 in the middle of the bed) times its course over time in mm, both smoothed.
CO=np.array([0.9999999999999988,0.08628240625932643,-0.1696040047094785,-0.10095676345868065,0.10844610827994966,0.013376985573106997,0.04926460671008497,-0.10203480775794564,-0.0791593707374596,-0.5813190752741695,0.05095187900068844,-0.07913689302854106,0.06869050009071302,0.0035972316806435777,0.03097593969349267])
cour=np.array([0.0,0.014242249756524099,0.028735443135819896,0.04323351668642524,0.05758161690606282,0.07180628108692678,0.0853305781209492,0.09817364165192288,0.1100991171779344,0.12095023233676881,0.1305257373264441,0.1387000935502104])
T=np.array([0.004173798616667075,4.012313708866668,8.024794210783337,12.02540412935,16.022862725699998,20.078545010966664,24.081939496216666,28.09174020576667,32.0921881424,36.0920998311,40.08448916703334,44.09757794949999])
END=T[-1]
def rise(m): return float(np.interp(m,T,cour))
def A2(x,y): return np.array([x**i*y**j for i in range(5) for j in range(5-i)])
def P(x,y): return float(A2(x,y)@CO)
pat=np.array([[P(x,y) for x in np.linspace(-1,1,9)] for y in np.linspace(-1,1,9)])
