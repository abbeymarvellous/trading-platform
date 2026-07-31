<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::table('pairs', function (Blueprint $table) {
            $table->string('poi_tolerance_mode_override', 20)->nullable()->after('poi_tolerance_pct_override');
            // decimal(12,8), NOT the (8,4) used by poi_tolerance_pct_override --
            // price-percentage tolerance values are genuinely tiny (the
            // calibrated default is ~0.000125 = 0.0125%), and (8,4) would
            // round that to 0.0001, silently losing the precision the
            // whole point of this mode depends on.
            $table->decimal('poi_tolerance_price_pct_override', 12, 8)->nullable()->after('poi_tolerance_mode_override');
        });
    }

    public function down(): void
    {
        Schema::table('pairs', function (Blueprint $table) {
            $table->dropColumn(['poi_tolerance_mode_override', 'poi_tolerance_price_pct_override']);
        });
    }
};
