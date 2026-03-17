import pandas as pd
import numpy as np

def run_simulation(csv_path, symbol_name, trailing_stop_range):
    df = pd.read_csv(csv_path)
    
    # Ensure numeric
    df['high'] = pd.to_numeric(df['high'])
    df['low'] = pd.to_numeric(df['low'])
    df['close'] = pd.to_numeric(df['close'])
    df['open'] = pd.to_numeric(df['open'])
    
    results = []
    
    for ts_pct in trailing_stop_range:
        # Initial conditions
        entry_price = df.iloc[0]['open']
        peak_seen = entry_price
        exit_price = None
        exit_minute = None
        
        # Simulation Loop
        for i, row in df.iterrows():
            # During this 1m candle:
            # 1. Price can go up to HIGH
            # 2. Price can go down to LOW
            
            # Simple modeling: check high first (update peak), then low (check stop)
            if row['high'] > peak_seen:
                peak_seen = row['high']
            
            # Trailing stop level based on the peak reached SO FAR
            stop_level = peak_seen * (1 - ts_pct / 100)
            
            # Check if the candle breached the stop
            if row['low'] <= stop_level:
                exit_price = stop_level
                exit_minute = i
                break
        
        if exit_price is None:
            exit_price = df.iloc[-1]['close']
            exit_minute = len(df) - 1
            
        profit_pct = (exit_price - entry_price) / entry_price * 100
        results.append({
            "Symbol": symbol_name,
            "TS_Pct": ts_pct,
            "Entry": entry_price,
            "Peak": peak_seen,
            "Exit": exit_price,
            "Min": exit_minute,
            "Profit%": profit_pct
        })
        
    return pd.DataFrame(results)

def main():
    # Test a wider range of trailing stops
    ts_range = [5, 10, 15, 20, 25, 30, 40, 50]
    
    wnx_res = run_simulation("C:\\Users\\user\\Downloads\\WNXUSDT_klines_4h.csv", "WNX", ts_range)
    neos_res = run_simulation("C:\\Users\\user\\Downloads\\NEOSUSDT_klines_4h.csv", "NEOS", ts_range)
    
    final_df = pd.concat([wnx_res, neos_res])
    
    print("\n" + "="*80)
    print("  DETAILED EXIT SIMULATION (Trailing Stop Sensitivity)")
    print("="*80)
    print(final_df.to_string(index=False))
    
    # Save to file for permanent record
    final_df.to_csv("exit_logic_backtest_results.csv", index=False)
    print(f"\n[SUCCESS] Results saved to exit_logic_backtest_results.csv")
    
if __name__ == "__main__":
    main()
