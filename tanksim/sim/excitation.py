import numpy as np

class Excitation:
    def __init__(self,configs,duration,streams):
        self.configs=configs
        self.tables={}
        self.boundaries=[]
        for i,c in enumerate(configs):
            kind=c['kind']
            if kind=='prbs':
                hold=c.get('hold',1)
                times=np.arange(int(np.floor(duration/hold))+2)*hold
                signs=streams.get('input','excitation',i).choice([-1,1],size=len(times))
                values=c.get('bias',0)+c.get('amplitude',0)*signs
            elif kind=='steps':
                times,values=np.array(c['points']).T
            elif kind=='csv':
                a=np.array(c['rows']); times,values=a[:,0],a[:,i+1]
            else: continue
            self.tables[i]=(times,values)
            self.boundaries.extend(float(t) for t in times if 0<t<duration)
        self.boundaries=sorted(set(self.boundaries))

    def value(self,t):
        out=[]
        for i,c in enumerate(self.configs):
            if i in self.tables:
                times,values=self.tables[i]
                out.append(values[max(0,np.searchsorted(times,t+1e-12,side='right')-1)])
            elif c['kind']=='sine':
                out.append(c.get('bias',0)+c.get('amplitude',0)*np.sin(2*np.pi*t/c.get('period',10)+c.get('phase',0)))
            else: out.append(c.get('bias',0))
        return np.array(out)
