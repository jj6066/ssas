"""First independent computation: cache -> reliable fragments + ambiguity evidence."""
import argparse
from pathlib import Path
import time
from .common import digest,load_config,output_directory
from .online import online
from .storage import load_observations,save_tracklets


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cache',type=Path,required=True)
    p.add_argument('--config',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--geometry',type=Path)
    p.add_argument('--mode',choices=['ocsort','reid','hierarchical','mht','global'],required=True)
    a=p.parse_args();c=load_config(a.config)
    frames,observations,source,snapshot=load_observations(a.cache,a.geometry)
    if snapshot is not None:
        from .associate import physical_configuration
        physical_configuration(c,snapshot)
    began=time.perf_counter();nodes,events,predictions,assignments=online(frames,c,a.mode)
    out=output_directory(a.output)
    manifest=dict(status='succeeded',stage='tracklets',mode=a.mode,cache=str(a.cache.resolve()),
        cache_sha256=source['cache_sha256'],video_sha256=source['video_sha256'],config=c,
        config_sha256=digest(a.config),geometry=None if a.geometry is None else str(a.geometry.resolve()),
        geometry_sha256=None if a.geometry is None else digest(a.geometry),
        frames=len(frames),detections=len(observations),assigned_observations=len(assignments),
        tracklets=len(nodes),reliable_tracklets=sum(len(n.observations)>=c['minimum_tracklet_observations'] for n in nodes),
        ambiguities=len(events),processing_seconds=time.perf_counter()-began,
        physical_constraints_available=snapshot is not None,
        permanent_ids_committed=False)
    save_tracklets(out,nodes,events,predictions,assignments,manifest)
    print(f'{a.mode}: {len(nodes)} fragments, {len(events)} ambiguity events; {out}')


if __name__=='__main__':main()
