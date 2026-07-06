<?php

namespace App\Models;

use Database\Factories\EaVersionFactory;
use Illuminate\Database\Eloquent\Factories\HasFactory;
use Illuminate\Database\Eloquent\Model;

class EaVersion extends Model
{
    /** @use HasFactory<EaVersionFactory> */
    use HasFactory;

    protected $fillable = [
        'version_number',
        'file_path',
        'release_notes',
        'released_at',
    ];

    protected function casts(): array
    {
        return [
            'released_at' => 'datetime',
        ];
    }
}
