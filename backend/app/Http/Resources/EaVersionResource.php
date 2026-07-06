<?php

namespace App\Http\Resources;

use App\Models\EaVersion;
use Illuminate\Http\Request;
use Illuminate\Http\Resources\Json\JsonResource;

/** @mixin EaVersion */
class EaVersionResource extends JsonResource
{
    public function toArray(Request $request): array
    {
        return [
            'id' => $this->id,
            'version_number' => $this->version_number,
            'file_path' => $this->file_path,
            'release_notes' => $this->release_notes,
            'released_at' => $this->released_at?->toIso8601String(),
        ];
    }
}
