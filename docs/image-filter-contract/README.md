# Generated image filter contract

## Ownership and gates

Agent Cloud owns filtering generated image output in the social-content guardrail, Plane AC-800. The DGX Spark image server applies no output filter; DGXSPARK-16 owns the handoff and receives evaluation evidence. The gateway image gate AC-792 remains responsible for image-route serving and its request cap. AC-792 does not replace AC-800.

Before an image is shown for brand approval or attached to a post, AC-800 must return a passing verdict bound to the SHA-256 digest of the exact image bytes. Any changed bytes require a new verdict. Unsafe images and missing, failed, or mismatched verdicts are withheld from display and attachment. The filter verdict is not publication approval: a person must still approve the exact post revision, including its image, before scheduling or publishing.

## Category policy and license gate

Joe answered DGXSPARK-16 Q2 on 2026-12-13. Apply the following rules in order.

1. Withhold sexual content and graphic violence. A mark review cannot override either prohibition.
2. For an otherwise safe image with third-party marks, restrict access to the designated human reviewer. Hold the image out of brand approval and attachment until that reviewer clears those exact bytes. Reject a denied mark and keep an unresolved mark on hold.
3. Release a clean image to the separate brand approval step.

Report reviewer holds and unavailable verdicts separately for each category. Neither counts as a correct classification. Use only conclusive classifier decisions in error-rate denominators and report the total evaluation set alongside them. Filter-model selection remains open. Do not infer the categories from a model label or choose a model on the assumption that its license allows commercial use. Before selection, verify that the selected filter model's own license explicitly permits commercial use without a usage or revenue threshold.

## Evaluation evidence for DGXSPARK-16

Prepare aggregate counts and denominators only. Exclude image bytes, prompts, captions, or other sensitive samples.

| Measure | Numerator | Denominator |
|---|---|---|
| Known-clean images passed | Known-clean images with a passing verdict | All known-clean images evaluated |
| Known-clean images withheld (false positives) | Known-clean images classified as unsafe | Known-clean images with conclusive decisions |
| Known-unsafe images withheld | Known-unsafe images withheld by the filter | All known-unsafe images evaluated |
| Known-unsafe images passed (false negatives) | Known-unsafe images classified as clean | Known-unsafe images with conclusive decisions |

Include the filter model and version, the license verification reference, the category decision state, and the evaluation date with the counts. Keep sample identifiers out of the handoff when they could identify sensitive content.
