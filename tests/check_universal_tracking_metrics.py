"""Analytic fixtures for the official metric adapter; no real-video claims."""
import argparse
from aerialdata.universal_tracking.evaluate import official_metrics,event_metrics


def gt(frame,identity):
    return dict(frame=frame,vehicle_id=identity,bbox=[0,0,20,20],class_id=2)


def pred(frame,identity):
    return dict(frame=frame,persistent_vehicle_id=identity,bbox=[0,0,20,20],class_id=2)


def main():
    p=argparse.ArgumentParser();p.add_argument('--trackeval-dir',required=True);a=p.parse_args()
    actual=[gt(f,1) for f in range(4)]
    perfect=[pred(f,10) for f in range(4)]
    metrics,matched,reverse=official_metrics(actual,perfect,list(range(4)),[[2]],a.trackeval_dir,.5)
    assert metrics['IDF1']==metrics['HOTA']==metrics['AssociationAccuracy']==1.,metrics
    assert metrics['IDSwitch']==metrics['Fragmentation']==0,metrics
    print('PASS: perfect identity gives IDF1/HOTA/AssA 1 and zero ID switches')
    switched=[pred(f,10 if f<2 else 11) for f in range(4)]
    metrics,_,_=official_metrics(actual,switched,list(range(4)),[[2]],a.trackeval_dir,.5)
    assert metrics['IDSwitch']==1 and metrics['IDF1']==.5 and metrics['HOTA']<1,metrics
    print('PASS: one identity switch is measured; longer tracks are not accepted as ground truth')
    merged=[gt(f,1 if f<2 else 2) for f in range(4)]
    metrics,_,_=official_metrics(merged,perfect,list(range(4)),[[2]],a.trackeval_dir,.5)
    assert metrics['false_merge_rate']==1 and metrics['IDF1']==.5,metrics
    print('PASS: two physical vehicles merged into one predicted ID are flagged')
    events=event_metrics(dict(occlusion_events=[dict(vehicle_id=1,before_frame=0,after_frame=3)],
        competition_events=[dict(vehicle_id=1,before_frame=0,after_frame=3)]),matched,reverse)
    assert events['occlusion_recovery_rate']==1 and events['competition_wrong_pairing_rate']==0,events
    assert event_metrics({},matched,reverse)['occlusion_recovery_rate'] is None
    print('PASS: annotated event rates; missing event annotations remain null')


if __name__=='__main__':main()
