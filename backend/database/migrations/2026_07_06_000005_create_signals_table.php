<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('signals', function (Blueprint $table) {
            $table->id();
            $table->foreignId('pair_id')->constrained()->cascadeOnDelete();
            $table->enum('direction', ['buy', 'sell']);
            $table->decimal('entry_price', 18, 8);
            $table->decimal('sl_price', 18, 8);
            $table->decimal('tp_price', 18, 8);
            $table->enum('entry_type', ['QMR', 'SBR', 'RBS', 'SCOB_addon']);
            $table->foreignId('parent_signal_id')->nullable()->constrained('signals')->nullOnDelete();
            $table->timestamp('expiry_time');
            $table->json('reasoning_metadata');
            $table->timestamps();

            $table->index(['pair_id', 'created_at']);
            $table->index('expiry_time');
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('signals');
    }
};
