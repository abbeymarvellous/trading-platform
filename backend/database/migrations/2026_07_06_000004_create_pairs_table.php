<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('pairs', function (Blueprint $table) {
            $table->id();
            // Must exactly match the symbol name as it appears in the broker's own MT5
            // Market Watch window -- naming varies by broker, see PairsSeeder for caveats.
            $table->string('symbol');
            $table->enum('broker_source', ['deriv', 'forex_com']);
            $table->enum('entry_model_preference', ['QMR', 'SBR_RBS'])->default('QMR');
            $table->boolean('is_active')->default(true);
            $table->decimal('poi_tolerance_pct_override', 8, 4)->nullable();
            $table->decimal('zone_width_atr_multiplier_override', 8, 4)->nullable();
            $table->unsignedInteger('poi_lookback_candles_override')->nullable();
            $table->decimal('scob_stacking_risk_cap_pct_override', 8, 4)->nullable();
            $table->timestamps();

            $table->unique(['symbol', 'broker_source']);
            $table->index(['is_active', 'broker_source']);
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('pairs');
    }
};
