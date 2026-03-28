#ifndef POLYMARKET_DETECTOR_H
#define POLYMARKET_DETECTOR_H

#include <vector>
#include <string>
#include <unordered_map>
#include <chrono>
#include <algorithm>
#include <algorithm>
#include <fstream>
#include <sstream>
#include <optional>

namespace polymarket {

struct WalletFeatures {
    double wallet_age_hours = 0;
    int trade_count = 0;
    int unique_markets = 0;
    double total_volume_usd = 0;
    double avg_trade_size = 0;
    double max_trade_size = 0;
    double concentration_score = 0;
    double avg_time_before_resolution_hours = 0;
    int trades_last_24h = 0;
    int trades_last_3d = 0;
};

struct DetectionConfig {
    double min_trade_size_usd = 1000;
    double min_wallet_age_hours = 0;
    int max_markets_per_wallet = 5;
    int max_days_before_resolution = 3;
    double min_total_volume_usd = 5000;
    
    double weight_wallet_age = 0.15;
    double weight_trade_size = 0.25;
    double weight_trade_timing = 0.25;
    double weight_market_concentration = 0.20;
    
    double threshold_new_wallet = 0.7;
    double threshold_large_trade = 0.6;
    double threshold_late_trade = 0.6;
    double threshold_concentrated = 0.5;
    double threshold_insider_probability = 0.65;
};

struct DetectionResult {
    std::string wallet_address;
    bool is_insider = false;
    double probability = 0;
    
    double wallet_age_score = 0;
    double trade_size_score = 0;
    double timing_score = 0;
    double concentration_score = 0;
    
    double wallet_age_hours = 0;
    double trade_size_usd = 0;
    double time_before_resolution_hours = 0;
    int market_count = 0;
    
    std::vector<std::string> flags;
};

class FastDetector {
private:
    DetectionConfig config_;
    std::unordered_map<std::string, double> cached_scores_;
    
public:
    FastDetector() = default;
    
    explicit FastDetector(const DetectionConfig& config) : config_(config) {}
    
    void load_config(const std::string& path) {
        std::ifstream file(path);
        if (!file.is_open()) {
            return;
        }
        
        std::string line;
        while (std::getline(file, line)) {
            if (line.empty() || line[0] == '#') continue;
            
            size_t colon = line.find(':');
            if (colon == std::string::npos) continue;
            
            std::string key = line.substr(0, colon);
            std::string value = line.substr(colon + 1);
            
            auto trim = [](std::string& s) {
                s.erase(std::remove_if(s.begin(), s.end(), ::isspace), s.end());
            };
            trim(key);
            trim(value);
            
            if (key == "min_trade_size_usd") config_.min_trade_size_usd = std::stod(value);
            else if (key == "min_wallet_age_hours") config_.min_wallet_age_hours = std::stod(value);
            else if (key == "max_markets_per_wallet") config_.max_markets_per_wallet = std::stoi(value);
            else if (key == "min_total_volume_usd") config_.min_total_volume_usd = std::stod(value);
            else if (key == "weight_wallet_age") config_.weight_wallet_age = std::stod(value);
            else if (key == "weight_trade_size") config_.weight_trade_size = std::stod(value);
            else if (key == "weight_trade_timing") config_.weight_trade_timing = std::stod(value);
            else if (key == "weight_market_concentration") config_.weight_market_concentration = std::stod(value);
            else if (key == "threshold_insider_probability") config_.threshold_insider_probability = std::stod(value);
        }
    }
    
    double calculate_wallet_age_score(double wallet_age_hours) const {
        if (wallet_age_hours <= 1) return 1.0;
        if (wallet_age_hours <= 24) return 0.8;
        if (wallet_age_hours <= 168) return 0.5;
        return 0.2;
    }
    
    double calculate_trade_size_score(double max_trade_size, double total_volume) const {
        double score = 0.0;
        
        if (max_trade_size >= 50000) score = 1.0;
        else if (max_trade_size >= 10000) score = 0.8;
        else if (max_trade_size >= 5000) score = 0.6;
        else if (max_trade_size >= 1000) score = 0.3;
        else score = 0.1;
        
        if (total_volume >= 100000) score = std::min(1.0, score + 0.2);
        else if (total_volume >= 50000) score = std::min(1.0, score + 0.1);
        
        return score;
    }
    
    double calculate_timing_score(double avg_hours_before_resolution) const {
        if (avg_hours_before_resolution <= 24) return 1.0;
        if (avg_hours_before_resolution <= 72) return 0.8;
        if (avg_hours_before_resolution <= 168) return 0.5;
        return 0.2;
    }
    
    double calculate_concentration_score(int unique_markets, int trade_count) const {
        if (trade_count == 0) return 0;
        
        if (unique_markets == 1) return 1.0;
        if (unique_markets == 2) return 0.8;
        if (unique_markets <= 5) return 0.5;
        return 0.2;
    }
    
    DetectionResult detect(
        const std::string& wallet_address,
        const WalletFeatures& features
    ) {
        auto start = std::chrono::high_resolution_clock::now();
        
        DetectionResult result;
        result.wallet_address = wallet_address;
        
        if (features.total_volume_usd < config_.min_total_volume_usd) {
            result.is_insider = false;
            result.probability = 0;
            result.flags.push_back("Volume below threshold");
            return result;
        }
        
        result.wallet_age_score = calculate_wallet_age_score(features.wallet_age_hours);
        result.trade_size_score = calculate_trade_size_score(features.max_trade_size, features.total_volume_usd);
        result.timing_score = calculate_timing_score(features.avg_time_before_resolution_hours);
        result.concentration_score = calculate_concentration_score(features.unique_markets, features.trade_count);
        
        result.probability = 
            config_.weight_wallet_age * result.wallet_age_score +
            config_.weight_trade_size * result.trade_size_score +
            config_.weight_trade_timing * result.timing_score +
            config_.weight_market_concentration * result.concentration_score;
        
        result.probability = std::max(0.0, std::min(1.0, result.probability));
        
        result.is_insider = result.probability >= config_.threshold_insider_probability;
        
        result.wallet_age_hours = features.wallet_age_hours;
        result.trade_size_usd = features.max_trade_size;
        result.time_before_resolution_hours = features.avg_time_before_resolution_hours;
        result.market_count = features.unique_markets;
        
        if (result.wallet_age_score >= config_.threshold_new_wallet) {
            result.flags.push_back("New wallet (< 24h old)");
        }
        if (result.trade_size_score >= config_.threshold_large_trade) {
            result.flags.push_back("Large trade size");
        }
        if (result.timing_score >= config_.threshold_late_trade) {
            result.flags.push_back("Late trading (close to resolution)");
        }
        if (result.concentration_score >= config_.threshold_concentrated) {
            result.flags.push_back("Concentrated markets");
        }
        if (features.trade_count <= 3) {
            result.flags.push_back("Few trades");
        }
        
        auto end = std::chrono::high_resolution_clock::now();
        auto duration = std::chrono::duration_cast<std::chrono::microseconds>(end - start).count();
        
        return result;
    }
    
    std::vector<DetectionResult> detect_batch(
        const std::vector<std::pair<std::string, WalletFeatures>>& wallets
    ) {
        std::vector<DetectionResult> results;
        results.reserve(wallets.size());
        
        for (const auto& [addr, features] : wallets) {
            results.push_back(detect(addr, features));
        }
        
        std::sort(results.begin(), results.end(), 
            [](const DetectionResult& a, const DetectionResult& b) {
                return a.probability > b.probability;
            });
        
        return results;
    }
};

}

#endif
