"""PL-0492: one exact-BREP surface sampling per registered shape serves analysis + binding."""

from __future__ import annotations

import pytest
from test_cad_label_surface_analysis import _box

from packlab_core import cad_adapter
from packlab_core.cad_label_surface_analysis import (
    CadLabelSurfacePolicy,
    analyze_cad_label_surfaces,
)


def test_sampling_of_a_registered_shape_is_reused_and_bad_bounds_still_refused() -> None:
    model, brep = _box(label="sampling-cache")
    handle = brep.shape_handle
    cad_adapter._sample_regions.cache_clear()
    first = cad_adapter.sample_cad_surface_regions(handle, samples_per_axis=4)
    assert cad_adapter.sample_cad_surface_regions(handle, samples_per_axis=4) is first
    assert cad_adapter._sample_regions.cache_info().hits == 1
    other = cad_adapter.sample_cad_surface_regions(handle, samples_per_axis=5)
    assert other is not first and cad_adapter._sample_regions.cache_info().misses == 2
    with pytest.raises(cad_adapter.CadAdapterError, match="maximum_faces_invalid"):
        cad_adapter.sample_cad_surface_regions(handle, maximum_faces=True)  # True == 1
    # the cached sampling gives the same analysis as a fresh one
    policy = CadLabelSurfacePolicy((0, 0, 1), 0, 0)
    cached = analyze_cad_label_surfaces(model, brep, policy)
    cad_adapter._sample_regions.cache_clear()
    assert analyze_cad_label_surfaces(model, brep, policy) == cached
