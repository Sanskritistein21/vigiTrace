# Stream A cleaning: run the Bioconductor 'faers' package's deduplication (dedup_faers_ascii, copied
# unchanged into third_party/faers/) on one FAERS quarter exported by vigiTrace.
#
#   Rscript tools/faers_dedup.R <dir with demo/drug/indi/ther/reac/deleted .csv> <output kept.csv>
#
# The package's own preparation steps are reproduced here (unify.R): age converted to years with the
# same unit table, 2-letter reporter country as country_code. Its MedDRA standardisation needs a
# licensed MedDRA copy, so the reaction / indication text (FAERS already stores MedDRA preferred
# terms) is used as the "meddra_code" - one term, one code.
suppressPackageStartupMessages({ library(data.table); library(cli) })
args <- commandArgs(trailingOnly = TRUE)
d <- args[1]; out_file <- args[2]
rd <- function(f) fread(file.path(d, f), colClasses = "character", na.strings = c("", "NA"))

demo <- rd("demo.csv"); drug <- rd("drug.csv"); indi <- rd("indi.csv")
ther <- rd("ther.csv"); reac <- rd("reac.csv"); deleted <- rd("deleted.csv")
for (x in list(demo, drug, indi, ther, reac)) x[, `:=`(year = 2026L, quarter = "q3")]

# --- as in faers::unify.R -------------------------------------------------------
demo[, caseversion := as.integer(caseversion)]
demo[, age := as.numeric(age)]
demo[, age_in_years := fcase(
    age_cod == "DEC", age * 12L,
    age_cod == "YR" | age_cod == "YEAR", age,
    age_cod == "MON", age / 12L,
    age_cod == "WK" | age_cod == "WEEK", age / 52L,
    age_cod == "DY" | age_cod == "DAY", age / 365L,
    age_cod == "HR" | age_cod == "HOUR", age / 8760L,
    rep_len(TRUE, .N), age)]
demo[, country_code := fifelse(nchar(reporter_country) == 2L, reporter_country, NA_character_)]
drug[, drug_seq := as.integer(drug_seq)]
indi[, `:=`(indi_drug_seq = as.integer(indi_drug_seq), meddra_code = indi_pt)]
ther[, dsg_drug_seq := as.integer(dsg_drug_seq)]
reac[, meddra_code := pt]

source(file.path("third_party", "faers", "dedup_faers_ascii.R"))
t0 <- Sys.time()
kept <- dedup_faers_ascii(list(demo = demo, drug = drug, indi = indi, ther = ther, reac = reac),
                          deleted_cases = unique(deleted[, .(caseid)]))
fwrite(kept[, .(primaryid)], out_file)
cat(sprintf("faers dedup: %d reports in, %d kept (%.0fs)\n", nrow(demo), nrow(kept),
            as.numeric(difftime(Sys.time(), t0, units = "secs"))))
