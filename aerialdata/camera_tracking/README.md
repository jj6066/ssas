# SSAS camera tracking

The analysis worker uses the run's saved mode. Low uses iterative appearance
and motion association. High uses multi-scale detection and stationary
fragment checks. Parameters were promoted from the road_tracking_trial and
high_camera_trial JSON experiments on 2026-12-14. Change these production
copies independently of experiments. No case inputs live here.

## OSNet dependency

Upstream: https://github.com/KaiyangZhou/deep-person-reid
Source: upstream torchreid/models/osnet.py; accompanying LICENSE is MIT.
Weights: OSNet x1.0 MSMT17, from upstream docs/MODEL_ZOO.md:
https://drive.google.com/uc?export=download&id=1IosIFlLiulGIjwW3H8uMRmx3MzPwf86x

The local weight file is a deployment asset. Use the SHA256 in low.json.
Model loading is offline. Vehicle identity quality still needs independent validation.
