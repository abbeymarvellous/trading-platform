<?php

namespace App\Enums;

enum EntryType: string
{
    case QMR = 'QMR';
    case SBR = 'SBR';
    case RBS = 'RBS';
    case SCOBAddon = 'SCOB_addon';
}
