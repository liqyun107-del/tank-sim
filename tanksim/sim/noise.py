"""Stable per-domain, per-mechanism, per-channel PCG64 streams."""
import numpy as np

DOMAIN = {'target':1, 'source':2, 'fine':3, 'coarse':4, 'input':5}
MECHANISM = {'process':1, 'measurement':2, 'outlier':3, 'sign':4, 'dropout':5, 'excitation':6}

class RandomStreams:
    def __init__(self,seed,trial_id):
        self.seed, self.trial_id = seed, trial_id
        self.streams = {}

    def get(self,domain,mechanism,channel):
        key=(DOMAIN[domain],MECHANISM[mechanism],channel)
        if key not in self.streams:
            self.streams[key]=np.random.Generator(np.random.PCG64(np.random.SeedSequence([self.seed,self.trial_id,*key])))
        return self.streams[key]

    def normal(self,domain,mechanism,n):
        return np.array([self.get(domain,mechanism,i).standard_normal() for i in range(n)])

    def uniform(self,domain,mechanism,n):
        return np.array([self.get(domain,mechanism,i).random() for i in range(n)])

    def observe(self,domain,truth,installed,sampled,settings):
        n=len(truth)
        innovation=self.normal(domain,'measurement',n)
        outlier_draw=self.uniform(domain,'outlier',n)<settings['outlier_probability']
        sign=np.where(self.uniform(domain,'sign',n)<.5,-1,1)
        dropout_draw=self.uniform(domain,'dropout',n)<settings['dropout']
        sampled=np.asarray(installed,dtype=bool)&sampled
        valid=sampled&~dropout_draw
        outlier=sampled&outlier_draw
        value=truth+np.asarray(settings[domain+'_sigma'])*innovation+outlier_draw*sign*settings['outlier_amplitude']
        if settings['quantum']>0: value=settings['quantum']*np.round(value/settings['quantum'])
        if not np.isfinite(value).all():
            raise ValueError('测量数值溢出，请减小噪声、异常或量化参数')
        return dict(observation=np.where(valid,value,np.nan), innovation=innovation,
            installed=np.asarray(installed,dtype=bool),sampled=sampled,valid=valid,
            dropout=sampled&dropout_draw,outlier=outlier)
