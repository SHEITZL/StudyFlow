from typing import Annotated

from pydantic import BaseModel, Field


Count = Annotated[int | None, Field(ge=0, le=1_000_000)]


class RunIO(BaseModel):
    run_id: str = Field(default="", max_length=50)
    run_group_id: str = Field(default="", max_length=50)
    block_id: str = Field(default="", max_length=50)
    plan_lot: str = Field(default="Lot 1", max_length=50)
    timepoint: str = Field(default="", max_length=100)
    condition: str = Field(default="", max_length=100)
    instrument: str = Field(default="", max_length=100)
    device_type: str = Field(default="", max_length=50)
    samples: Count = None
    sample_replicates: Count = None
    pos_controls: Count = None
    pos_replicates: Count = None
    neg_controls: Count = None
    neg_replicates: Count = None
    calib_curves: Count = None
    calib_points: Count = None
    calib_replicates: Count = None
    curve_controls: Count = None
    cc_replicates: Count = None
