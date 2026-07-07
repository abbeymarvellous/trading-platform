<?php

namespace App\Enums;

enum PoiType: string
{
    case Ocl = 'ocl';
    case ResistanceKeyLevel = 'resistance_key_level';
    case SupportKeyLevel = 'support_key_level';
    case Rbs = 'rbs';
    case Sbr = 'sbr';
    case InverseOcl = 'inverse_ocl';

    /**
     * @return array<int, string>
     */
    public static function values(): array
    {
        return array_column(self::cases(), 'value');
    }
}
