import React from "react";
import PublicHeader from "@/components/home/PublicHeader";
import PublicFooter from "@/components/home/PublicFooter";
import HeroSection from "@/components/home/HeroSection";
import DemoSection from "@/components/home/DemoSection";
import ValueSection from "@/components/home/ValueSection";
import VideoGisSection from "@/components/home/VideoGisSection";
import SiteCoreSection from "@/components/home/SiteCoreSection";
import LongTermSection from "@/components/home/LongTermSection";
import BeforeAfterSection from "@/components/home/BeforeAfterSection";
import ProactiveSafetySection from "@/components/home/ProactiveSafetySection";
import UseCasesSection from "@/components/home/UseCasesSection";
import CtaSection from "@/components/home/CtaSection";

export default function Home() {
  return (
    <div className="min-h-screen bg-background">
      <PublicHeader />
      <main>
        <HeroSection />
        <DemoSection />
        <ValueSection />
        <VideoGisSection />
        <SiteCoreSection />
        <LongTermSection />
        <BeforeAfterSection />
        <ProactiveSafetySection />
        <UseCasesSection />
        <CtaSection />
      </main>
      <PublicFooter />
    </div>
  );
}