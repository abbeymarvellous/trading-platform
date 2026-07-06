<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('signal_deliveries', function (Blueprint $table) {
            $table->id();
            $table->foreignId('signal_id')->constrained()->cascadeOnDelete();
            $table->foreignId('subscriber_id')->constrained()->cascadeOnDelete();
            // A subscriber can run the same license across multiple MT5 accounts, each
            // polling independently, so delivery/execution is tracked per licensed_account
            // rather than per subscriber (not in the original spec list, added for correctness).
            $table->foreignId('licensed_account_id')->constrained()->cascadeOnDelete();
            $table->timestamp('delivered_at')->nullable();
            $table->timestamp('acknowledged_at')->nullable();
            $table->enum('execution_status', ['pending', 'placed', 'filled', 'expired', 'rejected'])
                ->default('pending');
            $table->timestamps();

            $table->unique(['signal_id', 'licensed_account_id']);
            $table->index(['licensed_account_id', 'delivered_at']);
            $table->index(['subscriber_id', 'execution_status']);
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('signal_deliveries');
    }
};
